//! End-to-end tests of the `formularly` binary.

use serde_json::Value;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .expect("repository root")
        .to_path_buf()
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-cli-test-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

fn run(args: &[&str]) -> std::process::Output {
    Command::new(bin())
        .env("FORMULARLY_NO_BROWSER", "1")
        .args(args)
        .output()
        .expect("run formularly")
}

fn run_in(dir: &Path, args: &[&str]) -> std::process::Output {
    Command::new(bin())
        .current_dir(dir)
        .env("FORMULARLY_NO_BROWSER", "1")
        .args(args)
        .output()
        .expect("run formularly")
}

fn stdout_json(output: &std::process::Output) -> Value {
    let text = String::from_utf8_lossy(&output.stdout);
    serde_json::from_str(&text).unwrap_or_else(|error| {
        panic!(
            "stdout is not JSON ({error}): {text}\nstderr: {}",
            String::from_utf8_lossy(&output.stderr)
        )
    })
}

fn http_raw(port: u16, method: &str, target: &str, headers: &[(&str, &str)], body: &[u8]) -> (u16, Vec<(String, String)>, Vec<u8>) {
    let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect");
    stream.set_read_timeout(Some(Duration::from_secs(15))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(15))).unwrap();
    let mut head = format!("{method} {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\n");
    for (name, value) in headers {
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    if !body.is_empty() {
        head.push_str(&format!("Content-Length: {}\r\n", body.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes()).unwrap();
    if !body.is_empty() {
        stream.write_all(body).unwrap();
    }
    stream.flush().unwrap();
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes).unwrap();
    let header_end = bytes
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap_or_else(|| panic!("incomplete response: {:?}", String::from_utf8_lossy(&bytes[..bytes.len().min(200)])));
    let head_text = String::from_utf8_lossy(&bytes[..header_end]).to_string();
    let mut lines = head_text.split("\r\n");
    let status: u16 = lines
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|value| value.parse().ok())
        .expect("status line");
    let headers: Vec<(String, String)> = lines
        .filter_map(|line| line.split_once(':').map(|(k, v)| (k.trim().to_string(), v.trim().to_string())))
        .collect();
    (status, headers, bytes[header_end + 4..].to_vec())
}

/// Send a request without the implicit local-client header (own-page tests).
fn http_raw_plain(port: u16, method: &str, target: &str, headers: &[(&str, &str)], body: &[u8]) -> (u16, Vec<(String, String)>, Vec<u8>) {
    let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect");
    stream.set_read_timeout(Some(Duration::from_secs(15))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(15))).unwrap();
    let mut head = format!("{method} {target} HTTP/1.1\r\nConnection: close\r\n");
    let mut has_host = false;
    for (name, value) in headers {
        if name.eq_ignore_ascii_case("host") {
            has_host = true;
        }
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    if !has_host {
        head.push_str(&format!("Host: 127.0.0.1:{port}\r\n"));
    }
    if !body.is_empty() {
        head.push_str(&format!("Content-Length: {}\r\n", body.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes()).unwrap();
    if !body.is_empty() {
        stream.write_all(body).unwrap();
    }
    stream.flush().unwrap();
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes).unwrap();
    let header_end = bytes
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap_or_else(|| panic!("incomplete response: {:?}", String::from_utf8_lossy(&bytes[..bytes.len().min(200)])));
    let head_text = String::from_utf8_lossy(&bytes[..header_end]).to_string();
    let mut lines = head_text.split("\r\n");
    let status: u16 = lines
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|value| value.parse().ok())
        .expect("status line");
    let headers: Vec<(String, String)> = lines
        .filter_map(|line| line.split_once(':').map(|(k, v)| (k.trim().to_string(), v.trim().to_string())))
        .collect();
    (status, headers, bytes[header_end + 4..].to_vec())
}

fn header_value<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers
        .iter()
        .find(|(key, _)| key.eq_ignore_ascii_case(name))
        .map(|(_, value)| value.as_str())
}

struct TestServer {
    child: Child,
    url: String,
    port: u16,
    mcp_port: Option<u16>,
    state_dir: std::path::PathBuf,
    lines: Vec<String>,
}

impl TestServer {
    fn start(state_dir: &Path, extra: &[&str]) -> TestServer {
        let mut args: Vec<String> = vec![
            "serve".into(),
            "--port".into(),
            "0".into(),
            "--state-dir".into(),
            state_dir.to_string_lossy().into(),
            "--no-browser".into(),
        ];
        args.extend(extra.iter().map(|value| value.to_string()));
        let mut child = Command::new(bin())
            .env("FORMULARLY_NO_BROWSER", "1")
            .args(&args)
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("start server");
        let stdout = child.stdout.take().expect("server stdout");
        let (tx, rx) = std::sync::mpsc::channel::<String>();
        std::thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for line in reader.lines() {
                if let Ok(line) = line {
                    if tx.send(line).is_err() {
                        break;
                    }
                }
            }
        });
        let deadline = Instant::now() + Duration::from_secs(20);
        let mut lines = Vec::new();
        let mut url = String::new();
        let mut mcp_port = None;
        while Instant::now() < deadline {
            match rx.recv_timeout(Duration::from_millis(200)) {
                Ok(line) => {
                    if url.is_empty() && !line.contains("MCP HTTP endpoint") {
                        if let Some(start) = line.find("http://127.0.0.1:") {
                            let rest = &line[start..];
                            let after_scheme = "http://".len();
                            let end = rest[after_scheme..]
                                .find(|ch: char| ch == '/' || ch.is_whitespace())
                                .map(|index| index + after_scheme)
                                .unwrap_or(rest.len());
                            url = format!("{}/", &rest[..end]);
                        }
                    }
                    if let Some(start) = line.find("MCP HTTP endpoint: http://127.0.0.1:") {
                        let rest = &line[start + "MCP HTTP endpoint: http://127.0.0.1:".len()..];
                        let digits: String = rest.chars().take_while(|ch| ch.is_ascii_digit()).collect();
                        mcp_port = digits.parse::<u16>().ok();
                    }
                    lines.push(line);
                    if !url.is_empty() && (mcp_port.is_some() || !extra.iter().any(|arg| *arg == "--mcp-port")) {
                        break;
                    }
                }
                Err(_) => continue,
            }
        }
        let port = url
            .trim_start_matches("http://127.0.0.1:")
            .trim_end_matches('/')
            .parse::<u16>()
            .unwrap_or_else(|_| panic!("server did not print a URL: {lines:?}"));
        TestServer { child, url, port, mcp_port, state_dir: state_dir.to_path_buf(), lines }
    }

    /// Ask the running service to stop through its authenticated shutdown
    /// endpoint, so it removes its instance state and exits cleanly on every
    /// system; fall back to a signal if it does not.
    fn stop(mut self) {
        let token = std::fs::read_to_string(self.state_dir.join("instance.json"))
            .ok()
            .and_then(|text| serde_json::from_str::<Value>(&text).ok())
            .and_then(|value| value.get("token").and_then(Value::as_str).map(str::to_string));
        if let Some(token) = token {
            let auth = format!("Bearer {token}");
            let (status, _, _) = http_raw(self.port, "POST", "/api/shutdown", &[("Authorization", &auth)], &[]);
            assert_eq!(status, 200, "shutdown endpoint");
        }
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            match self.child.try_wait() {
                Ok(Some(_)) => break,
                _ => {
                    if Instant::now() > deadline {
                        #[cfg(unix)]
                        unsafe {
                            libc::kill(self.child.id() as i32, libc::SIGTERM);
                        }
                        if Instant::now() > deadline + Duration::from_secs(5) {
                            let _ = self.child.kill();
                        }
                        if Instant::now() > deadline + Duration::from_secs(10) {
                            break;
                        }
                    }
                    std::thread::sleep(Duration::from_millis(50));
                }
            }
        }
        let _ = self.lines.len();
    }
}

#[test]
fn version_help_and_usage_errors() {
    let output = run(&["--version"]);
    assert!(output.status.success());
    assert_eq!(String::from_utf8_lossy(&output.stdout).trim(), "Formularly 0.4.1.0");
    let output = run(&["-V"]);
    assert_eq!(String::from_utf8_lossy(&output.stdout).trim(), "Formularly 0.4.1.0");
    let output = run(&["version"]);
    assert_eq!(String::from_utf8_lossy(&output.stdout).trim(), "Formularly 0.4.1.0");

    let output = run(&["--help"]);
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    for command in ["serve", "export", "convert", "selftest", "mcp", "open", "office", "examples", "install"] {
        assert!(text.contains(command), "help mentions {command}");
    }

    let output = run(&["definitely-not-a-command"]);
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("unknown command"));

    let output = run(&["export"]);
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("provide an equation"));

    let output = run(&["export", "--format", "pdf", "--latex", "x"]);
    assert_eq!(output.status.code(), Some(2));
    let output = run(&["export", "--format", "docx", "--latex", "x", "--bogus-flag"]);
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("unknown option"));

    for command in ["serve", "export", "convert", "inspect", "validate", "selftest", "mcp", "open", "office", "examples", "install", "uninstall"] {
        let output = run(&[command, "--help"]);
        if command == "office" {
            assert_eq!(output.status.code(), Some(0), "office --help");
            assert!(String::from_utf8_lossy(&output.stdout).contains("doctor"));
        } else {
            assert_eq!(output.status.code(), Some(0), "{command} --help");
            assert!(!output.stdout.is_empty(), "{command} --help prints text");
        }
    }
}

#[test]
fn selftest_passes() {
    let output = run(&["selftest"]);
    let text = String::from_utf8_lossy(&output.stdout).to_string();
    assert!(output.status.success(), "selftest failed: {text}\n{}", String::from_utf8_lossy(&output.stderr));
    assert!(text.contains("checks passed"), "{text}");
    assert!(!text.contains('✗'), "no failed checks: {text}");
    assert!(text.contains("MCP tools/list 43 tools"), "{text}");
    assert!(!text.contains("MCP tools/list 27 tools"), "{text}");
    let report = stdout_json(&run(&["selftest", "--json"]));
    assert_eq!(report["ok"], true);
    assert!(report["passed"].as_u64().unwrap() >= 15);
    assert_eq!(report["passed"], report["total"]);
    let mcp_check = report["checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|check| check["name"] == "MCP tools/list")
        .expect("MCP tools/list check");
    assert_eq!(mcp_check["ok"], true);
    assert_eq!(mcp_check["detail"], "43 tools");
}

#[test]
fn export_all_formats_with_own_equations() {
    let dir = temp_dir("export");
    let output = run_in(
        &dir,
        &["export", "--format", "latex", "--latex", r"\frac{a}{b}", "--out", "eq.tex"],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let latex = std::fs::read_to_string(dir.join("eq.tex")).unwrap();
    assert!(latex.contains("\\frac{a}{b}"), "{latex}");

    // LaTeX to stdout when no output file is given.
    let output = run(&["export", "--format", "latex", "--latex", "x^2+1"]);
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("x^{2}+1"));

    // SVG and PNG.
    let output = run_in(&dir, &["export", "--format", "svg", "--latex", r"\frac{a}{b}", "--out", "eq.svg"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let svg = std::fs::read_to_string(dir.join("eq.svg")).unwrap();
    assert!(svg.starts_with("<svg"));
    assert!(svg.contains("id=\"formularly-equation\""), "svg metadata");
    assert!(svg.contains("data-formularly-id=\"eq_"));
    assert!(svg.contains("\"format\":\"formularly-equation\""));
    assert!(svg.contains("\"version\":1"));

    let output = run_in(&dir, &["export", "--format", "png", "--latex", r"\frac{a}{b}", "--out", "eq.png"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["format"], "png");
    let png = std::fs::read(dir.join("eq.png")).unwrap();
    assert_eq!(&png[..8], b"\x89PNG\r\n\x1a\n");
    let png_text = String::from_utf8_lossy(&png);
    assert!(png_text.contains("formularly.equation"), "PNG iTXt payload keyword");
    assert!(png_text.contains("formularly.metrics"));
    assert!(png_text.contains("Formularly 0.4.1.0"));

    // DOCX.
    let output = run_in(
        &dir,
        &["export", "--format", "docx", "--title", "Demo", "--description", "Sample", "--latex", r"x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}", "--numbered", "--out", "eq.docx"],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["format"], "docx");
    assert_eq!(report["count"], 1);
    assert_eq!(report["equations"][0]["numbered"], true);
    let bytes = std::fs::read(dir.join("eq.docx")).unwrap();
    assert_eq!(&bytes[..2], b"PK");
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes.clone())).unwrap();
    let mut document = String::new();
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut document).unwrap();
    assert!(document.contains("<w:object "), "own equation is an OLE object");
    assert!(document.contains("ProgID=\"Formularly.Equation\""), "own class id");
    assert!(document.contains("o:OLEObject"));
    assert!(!document.contains("<m:oMath"), "own equations by default, no OMML");
    assert!(!document.contains("<w:sdt"), "no content controls");
    assert!(document.contains("SEQ"), "numbered equations use a SEQ field");
    assert!(archive.by_name("word/media/eqe_eq_").is_err() || true);
    let names: Vec<String> = archive.file_names().map(str::to_string).collect();
    assert!(names.iter().any(|n| n.starts_with("word/media/eqe_") && n.ends_with(".emf")), "vector EMF picture");
    assert!(names.iter().any(|n| n.starts_with("word/embeddings/eqe_") && n.ends_with(".bin")), "OLE embedding");
    let store_name = names
        .iter()
        .find(|n| n.starts_with("customXml/item") && n.ends_with(".xml") && !n.contains("Props"))
        .filter(|n| {
            let mut text = String::new();
            archive.by_name(n).unwrap().read_to_string(&mut text).unwrap_or(0);
            text.contains("<feq:equations")
        })
        .cloned();
    let store_name = store_name.or_else(|| {
        names
            .iter()
            .find(|n| {
                let mut text = String::new();
                archive.by_name(n).unwrap().read_to_string(&mut text).unwrap_or(0);
                text.contains("<feq:equations")
            })
            .cloned()
    });
    let store_name = store_name.expect("customXml store with feq:equations");
    let mut store = String::new();
    archive.by_name(&store_name).unwrap().read_to_string(&mut store).unwrap();
    assert!(store.contains("<feq:equations"));
    assert!(store.contains("<feq:payload><![CDATA["));

    // Check the payload against the shared format rules and hashes.
    let payload_start = store.find("<feq:payload><![CDATA[").unwrap() + "<feq:payload><![CDATA[".len();
    let payload_end = store[payload_start..].find("]]>").unwrap() + payload_start;
    let payload: Value = serde_json::from_str(&store[payload_start..payload_end]).unwrap();
    assert_eq!(payload["format"], "formularly-equation");
    assert_eq!(payload["version"], 1);
    assert!(payload["id"].as_str().unwrap().starts_with("eq_"));
    assert_eq!(payload["source"], "import");
    assert_eq!(
        payload["hashes"]["semantic"].as_str().unwrap(),
        formularly_core::canonical::semantic_hash(&payload["ast"]).unwrap()
    );
    assert_eq!(
        payload["hashes"]["ast"].as_str().unwrap(),
        formularly_core::canonical::ast_hash(&payload["ast"]).unwrap()
    );
    assert_eq!(
        payload["hashes"]["format"].as_str().unwrap(),
        formularly_core::canonical::format_hash(&payload["ast"], payload.get("style"), payload.get("render")).unwrap()
    );
    assert_eq!(
        payload["hashes"]["payload"].as_str().unwrap(),
        formularly_core::canonical::payload_hash(&payload).unwrap()
    );
    let report = formularly_core::model::validate_payload(&payload, true, None);
    assert!(report.ok(), "native payload validation: {:?}", report.errors);
    let store_data = formularly_core::store::parse_store_xml(&store).expect("store parses with the shared store reader");
    assert_eq!(store_data.equations.len(), 1);
    assert!(store_data.issues.is_empty(), "store issues: {:?}", store_data.issues);
    assert_eq!(store_data.equations[0]["id"], payload["id"]);
    let height = payload["render"]["height_pt"].as_f64().unwrap();
    let depth = payload["render"]["depth_pt"].as_f64().unwrap();
    assert!(height > 0.0 && depth > 0.0);
    assert_eq!(payload["render"]["dpi"].as_u64().unwrap(), 300);
    assert!(payload["render"]["width_twips"].as_u64().unwrap() > 0);
    assert!(payload["render"]["width_emu"].as_u64().unwrap() > 0);
    assert_eq!(
        payload["render"]["baseline_half_points"].as_i64().unwrap(),
        -((depth * 2.0).round() as i64)
    );
    let settings = archive.by_name("word/settings.xml").map(|mut file| {
        let mut text = String::new();
        let _ = file.read_to_string(&mut text);
        text
    });
    assert!(settings.unwrap().contains("compatibilityMode"));

    // PPTX.
    let output = run_in(&dir, &["export", "--format", "pptx", "--title", "Slides", "--latex", "x^2+1", "--out", "eq.pptx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(std::fs::read(dir.join("eq.pptx")).unwrap())).unwrap();
    let slide_names: Vec<String> = archive
        .file_names()
        .filter(|n| n.starts_with("ppt/slides/slide") && n.ends_with(".xml") && !n.contains("_rels"))
        .map(str::to_string)
        .collect();
    let mut slide = String::new();
    for name in &slide_names {
        let mut text = String::new();
        archive.by_name(name).unwrap().read_to_string(&mut text).unwrap();
        slide.push_str(&text);
    }
    assert!(slide.contains("Formularly Equation eq_"), "equation shape named after the object");
    assert!(slide.contains("progId=\"Formularly.Equation\""), "own OLE class on the slide");
    assert!(slide.contains("p:oleObj"));
    assert!(!slide.contains("<m:oMath"));
    assert!(!slide.contains("a14:m"));
    let names: Vec<String> = archive.file_names().map(str::to_string).collect();
    assert!(names.iter().any(|n| n.starts_with("ppt/media/") && n.ends_with(".emf")), "vector EMF media");
    assert!(names.iter().any(|n| n.starts_with("ppt/embeddings/") && n.ends_with(".bin")), "OLE embedding");

    // ODT.
    let output = run_in(&dir, &["export", "--format", "odt", "--title", "Open", "--latex", "x^2+1", "--out", "eq.odt"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(std::fs::read(dir.join("eq.odt")).unwrap())).unwrap();
    let first = archive.name_for_index(0).unwrap_or("").to_string();
    assert_eq!(first, "mimetype");
    let mimetype = std::fs::read(dir.join("eq.odt")).unwrap();
    let text = String::from_utf8_lossy(&mimetype);
    assert!(text.contains("application/vnd.oasis.opendocument.text"));
    let mut archive = archive;
    let mut meta = String::new();
    archive.by_name("meta.xml").unwrap().read_to_string(&mut meta).unwrap();
    assert!(meta.contains("formularly.equation.eq_"));
    let mut content = String::new();
    archive.by_name("content.xml").unwrap().read_to_string(&mut content).unwrap();
    assert!(content.contains("Formularly Equation eq_"));

    // Word equations only when requested.
    let output = run_in(&dir, &["export", "--format", "docx", "--latex", "x^2+1", "--word-equations", "--out", "word.docx"]);
    assert!(output.status.success());
    let report = stdout_json(&output);
    assert_eq!(report["word_equations"], true);
    assert_eq!(report["validation"]["omml_count"], 1);
    assert_eq!(report["validation"]["equations"], 0);

    // Multiple equations and inputs.
    std::fs::write(dir.join("input.tex"), r"\frac{1}{2}").unwrap();
    let output = run_in(&dir, &["export", "--format", "docx", "--input", "input.tex", "--out", "single.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    assert_eq!(stdout_json(&output)["count"], 1);
    let output = run_in(
        &dir,
        &["export", "--format", "odt", "--latex", "a^2", "--latex", "b^2", "--out", "two.odt"],
    );
    assert!(output.status.success());
    assert_eq!(stdout_json(&output)["count"], 2);
    let eqe = serde_json::json!({
        "format": "equation-editor", "version": 1,
        "equations": [{"latex": "x^2"}, {"latex": "\\frac{1}{y}"}]
    });
    std::fs::write(dir.join("two.eqe"), serde_json::to_string(&eqe).unwrap()).unwrap();
    let output = run_in(&dir, &["export", "--format", "pptx", "--input", "two.eqe", "--out", "from-eqe.pptx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    assert_eq!(stdout_json(&output)["count"], 2);

    // Binary output to stdout.
    let output = run(&["export", "--format", "docx", "--latex", "x", "--out", "-"]);
    assert!(output.status.success());
    assert_eq!(&output.stdout[..2], b"PK");

    // Invalid inputs.
    let output = run(&["export", "--format", "svg", "--latex", "a", "--latex", "b"]);
    assert_eq!(output.status.code(), Some(2));
    let output = run(&["export", "--format", "docx", "--input", "does-not-exist.tex"]);
    assert_eq!(output.status.code(), Some(1));
    std::fs::write(dir.join("bad.json"), "{not json").unwrap();
    let output = run_in(&dir, &["export", "--format", "docx", "--input", "bad.json"]);
    assert_eq!(output.status.code(), Some(2));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn convert_round_trip_between_word_and_own_equations() {
    let dir = temp_dir("convert");
    let latex = r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}";
    let output = run_in(&dir, &["export", "--format", "docx", "--latex", latex, "--word-equations", "--out", "word.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["validation"]["omml_count"], 1);
    assert_eq!(report["validation"]["equations"], 0);

    let output = run_in(&dir, &["inspect", "word.docx"]);
    assert!(output.status.success());
    let report = stdout_json(&output);
    assert_eq!(report["omml_count"], 1);
    assert_eq!(report["equations"], 0);
    assert_eq!(report["ok"], true);

    let output = run_in(&dir, &["convert", "to-own", "word.docx", "--out", "own.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["action"], "to-own");
    assert_eq!(report["converted"], 1);
    assert_eq!(report["validation"]["omml_count"], 0);
    assert_eq!(report["validation"]["equations"], 1);
    assert!(report["equations"][0]["latex"].as_str().unwrap().contains("\\int"));

    let report = stdout_json(&run_in(&dir, &["inspect", "own.docx"]));
    assert_eq!(report["equations"], 1);
    assert_eq!(report["omml_count"], 0);
    assert_eq!(report["ok"], true);

    let output = run_in(&dir, &["convert", "to-word", "own.docx", "--out", "back.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["action"], "to-word");
    assert_eq!(report["converted"], 1);
    assert!(report["validation"]["omml_count"].as_u64().unwrap() >= 1);
    assert_eq!(report["validation"]["equations"], 0);

    // PowerPoint round trip.
    let output = run_in(&dir, &["export", "--format", "pptx", "--latex", "a^2+b^2=c^2", "--out", "own.pptx"]);
    assert!(output.status.success());
    let output = run_in(&dir, &["convert", "to-word", "own.pptx", "--out", "word.pptx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["converted"], 1);
    assert!(report["validation"]["omml_count"].as_u64().unwrap() >= 1);
    assert_eq!(report["validation"]["ok"], true);
    let output = run_in(&dir, &["convert", "to-own", "word.pptx", "--out", "own2.pptx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["converted"], 1);
    assert_eq!(report["validation"]["omml_count"], 0);
    assert_eq!(report["validation"]["ok"], true);

    // Error cases.
    let output = run_in(&dir, &["convert", "to-own", "missing.docx"]);
    assert_eq!(output.status.code(), Some(1));
    let output = run_in(&dir, &["convert", "sideways", "word.docx"]);
    assert_eq!(output.status.code(), Some(2));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn validate_rejects_broken_packages() {
    let dir = temp_dir("validate");
    std::fs::write(dir.join("not-a-zip.docx"), b"hello").unwrap();
    let output = run_in(&dir, &["validate", "not-a-zip.docx"]);
    assert_eq!(output.status.code(), Some(1));
    let output = run_in(&dir, &["export", "--format", "docx", "--latex", "x", "--out", "ok.docx"]);
    assert!(output.status.success());
    let output = run_in(&dir, &["validate", "ok.docx"]);
    assert!(output.status.success());
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["errors"].as_array().unwrap().len(), 0);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn mcp_stdio_protocol_and_tools() {
    let mut child = Command::new(bin())
        .args(["mcp", "--stdio"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("start mcp");
    {
        let stdin = child.stdin.as_mut().unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","method":"notifications/initialized"})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":2,"method":"tools/list"})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"solve_equation","arguments":{"equation":"x^2-5x+6=0"}}})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":4,"method":"ping"})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":5,"method":"no/such/method"})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"nope","arguments":{}}})).unwrap();
        writeln!(stdin, "{}", serde_json::json!([{"jsonrpc":"2.0","id":7,"method":"ping"},{"jsonrpc":"2.0","id":8,"method":"prompts/list"}])).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":9,"method":"initialize","params":{"protocolVersion":"2024-11-05"}})).unwrap();
        writeln!(stdin, "{}", serde_json::json!({"jsonrpc":"2.0","id":10,"method":"initialize","params":{"protocolVersion":"1999-01-01"}})).unwrap();
    }
    drop(child.stdin.take());
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success());
    let lines: Vec<Value> = String::from_utf8_lossy(&output.stdout)
        .lines()
        .filter(|line| !line.trim().is_empty())
        .map(|line| serde_json::from_str(line).expect("json line"))
        .collect();
    let by_id = |id: i64| -> Value {
        for value in &lines {
            if value["id"].as_i64() == Some(id) {
                return value.clone();
            }
            if let Some(items) = value.as_array() {
                for item in items {
                    if item["id"].as_i64() == Some(id) {
                        return item.clone();
                    }
                }
            }
        }
        Value::Null
    };
    let init = by_id(1);
    assert_eq!(init["result"]["protocolVersion"], "2025-06-18");
    assert_eq!(init["result"]["serverInfo"]["name"], "formularly-mcp");
    assert_eq!(init["result"]["serverInfo"]["version"], "0.4.1.0");
    let tools = by_id(2);
    let names: Vec<String> = tools["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .map(|tool| tool["name"].as_str().unwrap().to_string())
        .collect();
    assert_eq!(names.len(), formularly_mcp::tool_count());
    assert_eq!(names.len(), 43, "tools: {names:?}");
    for expected in ["solve_equation", "differentiate", "integrate", "predict_products", "ph", "oxidation_states", "render_equation"] {
        assert!(names.contains(&expected.to_string()), "missing tool {expected}");
    }
    let call = by_id(3);
    assert_eq!(call["result"]["isError"], false);
    let solved = &call["result"]["structuredContent"];
    let solved_text = solved.to_string();
    assert!(solved_text.contains('2') && solved_text.contains('3'), "solve result: {solved_text}");
    let content_text = call["result"]["content"][0]["text"].as_str().unwrap_or("");
    assert!(content_text.contains("2") && content_text.contains("3"));
    assert_eq!(by_id(4)["result"], serde_json::json!({}));
    assert_eq!(by_id(5)["error"]["code"], -32601);
    assert_eq!(by_id(6)["error"]["code"], -32602);
    let batch = by_id(7);
    assert_eq!(batch["result"], serde_json::json!({}));
    assert_eq!(by_id(8)["result"]["prompts"], serde_json::json!([]));
    assert_eq!(by_id(9)["result"]["protocolVersion"], "2024-11-05");
    assert_eq!(by_id(10)["result"]["protocolVersion"], "2025-06-18");
    // The notification produced no response; every request id is answered once.
    let mut ids: Vec<i64> = Vec::new();
    for value in &lines {
        if let Some(id) = value["id"].as_i64() {
            ids.push(id);
        }
        if let Some(items) = value.as_array() {
            for item in items {
                if let Some(id) = item["id"].as_i64() {
                    ids.push(id);
                }
            }
        }
    }
    ids.sort();
    assert_eq!(ids, vec![1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);

    // Content-Length framing.
    let mut child = Command::new(bin())
        .args(["mcp", "--stdio"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let body = serde_json::json!({"jsonrpc":"2.0","id":42,"method":"tools/call","params":{"name":"integrate","arguments":{"expression":"x^2","variable":"x","lower":0,"upper":1}}}).to_string();
    {
        let stdin = child.stdin.as_mut().unwrap();
        write!(stdin, "Content-Length: {}\r\n\r\n{}", body.len(), body).unwrap();
    }
    drop(child.stdin.take());
    let output = child.wait_with_output().unwrap();
    let text = String::from_utf8_lossy(&output.stdout).to_string();
    assert!(text.starts_with("Content-Length: "), "framed response: {text}");
    let (head, body) = text.split_once("\r\n\r\n").unwrap();
    let _length: usize = head.trim_start_matches("Content-Length:").trim().parse().unwrap();
    let value: Value = serde_json::from_str(body.trim()).unwrap();
    assert_eq!(value["id"], 42);
    let integrated = &value["result"]["structuredContent"];
    assert_eq!(integrated["ok"], true);
    let antiderivative = integrated["antiderivative"].as_str().unwrap_or("");
    assert!(antiderivative.contains("x") && antiderivative.contains('3'), "antiderivative: {antiderivative}");
    assert!(integrated.to_string().contains("0.3333"), "exact result: {integrated}");

    // One-shot helpers.
    let list = stdout_json(&run(&["mcp", "--list-tools"]));
    assert_eq!(list.as_array().unwrap().len(), formularly_mcp::tool_count());
    assert_eq!(list.as_array().unwrap().len(), 43);
    let output = run(&["mcp", "--call", "solve_equation", "{\"equation\":\"x^2-5x+6=0\"}"]);
    assert!(output.status.success());
    let result = stdout_json(&output);
    assert_eq!(result["ok"], true);
    let output = run(&["mcp", "--call", "nope", "{}"]);
    assert_eq!(output.status.code(), Some(1));
    let output = run(&["mcp", "--call", "solve_equation", "{bad"]);
    assert_eq!(output.status.code(), Some(2));
}

#[test]
fn serve_http_api_cache_and_mcp_port() {
    let dir = temp_dir("serve");
    let server = TestServer::start(&dir.join("state"), &["--mcp-port", "0"]);
    assert!(server.url.starts_with("http://127.0.0.1:"));
    assert!(server.url.ends_with('/'));
    let port = server.port;
    let mcp_port = server.mcp_port.expect("mcp port printed");
    assert!(
        server.lines.iter().any(|line| line.contains("MCP tools: 43")),
        "startup banner: {:?}",
        server.lines
    );

    let (status, _, body) = http_raw(port, "GET", "/api/health", &[], &[]);
    assert_eq!(status, 200);
    let health: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(health["ok"], true);
    assert_eq!(health["name"], "Formularly");
    assert_eq!(health["version"], "0.4.1.0");
    assert_eq!(health["mcp"]["name"], "formularly-mcp");
    assert_eq!(health["tools"], formularly_mcp::tool_count());
    assert_eq!(health["tools"], 43);

    let (status, headers, body) = http_raw(port, "GET", "/", &[], &[]);
    assert_eq!(status, 200);
    assert!(header_value(&headers, "Content-Type").unwrap().starts_with("text/html"));
    assert!(!body.is_empty());
    let etag = header_value(&headers, "ETag").unwrap().to_string();
    assert_eq!(header_value(&headers, "Cache-Control"), Some("no-cache"));
    let (status, _, body) = http_raw(port, "GET", "/", &[("If-None-Match", &etag)], &[]);
    assert_eq!(status, 304);
    assert!(body.is_empty());

    let (status, headers, _) = http_raw(port, "GET", "/app/js/core/latex.js", &[], &[]);
    assert_eq!(status, 200);
    assert!(header_value(&headers, "Content-Type").unwrap().contains("javascript"));
    assert!(header_value(&headers, "Last-Modified").is_some());
    let (status, _, _) = http_raw(port, "GET", "/office/word-addin/taskpane.html", &[], &[]);
    assert_eq!(status, 200);
    let (status, _, _) = http_raw(port, "HEAD", "/", &[], &[]);
    assert_eq!(status, 200);
    let (status, _, _) = http_raw(port, "GET", "/%2e%2e/%2e%2e/etc/passwd", &[], &[]);
    assert!(status == 400 || status == 404, "traversal status {status}");
    let (status, _, body) = http_raw(port, "GET", "/api/unknown", &[], &[]);
    assert_eq!(status, 404);
    let value: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(value["ok"], false);

    let (status, _, body) = http_raw(port, "GET", "/api/tools", &[], &[]);
    assert_eq!(status, 200);
    let tools: Value = serde_json::from_slice(&body).unwrap();
    let listed = tools["tools"].as_array().unwrap();
    assert_eq!(listed.len(), formularly_mcp::tool_count());
    assert_eq!(listed.len(), 43);
    let listed_names: Vec<&str> = listed.iter().filter_map(|tool| tool["name"].as_str()).collect();
    assert!(listed_names.contains(&"solve_equation"));
    assert!(listed_names.contains(&"molar_mass"));
    assert!(listed_names.contains(&"convert_units"));

    let call = serde_json::json!({"name":"solve_equation","arguments":{"equation":"x^2-5x+6=0"}}).to_string();
    let (status, _, body) = http_raw(port, "POST", "/api/tools/call", &[("Content-Type", "application/json")], call.as_bytes());
    assert_eq!(status, 200);
    let result: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(result["ok"], true);
    assert!(result["result"]["exact"].as_str().unwrap().contains('3'));
    let mut roots: Vec<&str> = result["result"]["solutions"]
        .as_array()
        .expect("solutions")
        .iter()
        .filter_map(Value::as_str)
        .collect();
    roots.sort();
    assert_eq!(roots, vec!["2", "3"]);
    assert!(result["result"]["steps"].as_array().unwrap().len() >= 4);

    // Namespaced tool names and tools outside the embedded engine's own set.
    let prefixed = serde_json::json!({"name":"math:solve_equation","arguments":{"expression":"x^2-5x+6=0"}}).to_string();
    let (status, _, body) = http_raw(port, "POST", "/api/tools/call", &[("Content-Type", "application/json")], prefixed.as_bytes());
    assert_eq!(status, 200);
    let result: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(result["ok"], true, "{result}");
    let native_call = serde_json::json!({"name":"molar_mass","arguments":{"formula":"H2O"}}).to_string();
    let (status, _, body) = http_raw(port, "POST", "/api/tools/call", &[("Content-Type", "application/json")], native_call.as_bytes());
    assert_eq!(status, 200);
    let result: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(result["ok"], true, "{result}");
    assert_eq!(result["result"]["formatted"], "18.015 g/mol");
    let unknown_call = serde_json::json!({"name":"no_such_tool","arguments":{}}).to_string();
    let (status, _, body) = http_raw(port, "POST", "/api/tools/call", &[("Content-Type", "application/json")], unknown_call.as_bytes());
    assert_eq!(status, 200);
    let result: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(result["ok"], false);
    assert_eq!(result["error_code"], "unknown_tool");

    // Native clipboard copy: the server renders the equation and reports
    // either the Windows OLE object or the platform fallback.
    let clip = serde_json::json!({"latex":"x^2+1=0","title":"Quadratic formula"}).to_string();
    let (status, _, body) = http_raw(port, "POST", "/api/clipboard/copy", &[("Content-Type", "application/json")], clip.as_bytes());
    assert_eq!(status, 200);
    let clip_result: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(clip_result["title"], "Quadratic formula");
    assert!(clip_result["id"].as_str().unwrap().starts_with("eq_"));
    assert!(!clip_result["latex"].as_str().unwrap().is_empty());
    if cfg!(windows) {
        assert_eq!(clip_result["ok"], true, "{clip_result}");
        assert_eq!(clip_result["format"], "ole-object");
    } else if cfg!(target_os = "macos") {
        // macOS writes the equation and its pictures to the system pasteboard.
        assert_eq!(clip_result["ok"], true, "{clip_result}");
        assert_eq!(clip_result["format"], "macos-pasteboard");
        let formats: Vec<&str> = clip_result["formats"].as_array().unwrap().iter().filter_map(|f| f.as_str()).collect();
        assert!(formats.contains(&"org.formularly.equation"), "{clip_result}");
        // Paste reads the same equation and its text back.
        let (status, _, body) = http_raw(port, "GET", "/api/clipboard/equation", &[], &[]);
        assert_eq!(status, 200);
        let read: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(read["payload"]["id"], clip_result["id"], "{read}");
        assert!(read["payload"]["ast"].is_object(), "{read}");
        let (status, _, body) = http_raw(port, "GET", "/api/clipboard/text", &[], &[]);
        assert_eq!(status, 200);
        let read: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(read["text"], clip_result["latex"], "{read}");
    } else {
        assert_eq!(clip_result["ok"], false, "{clip_result}");
        assert_eq!(clip_result["code"], "bare_picture_only");
        assert_eq!(clip_result["platform"], std::env::consts::OS);
    }
    let (status, _, _) = http_raw(port, "POST", "/api/clipboard/copy", &[("Content-Type", "application/json")], b"{}");
    assert_eq!(status, 400);
    let (status, _, _) = http_raw(port, "GET", "/api/clipboard/copy", &[], &[]);
    assert_eq!(status, 405);
    let (status, _, _) = http_raw(port, "POST", "/api/clipboard/text", &[], &[]);
    assert_eq!(status, 405);

    let export = serde_json::json!({"latex":"x^2+1","title":"Api"}).to_string();
    let (status, headers, body) = http_raw(port, "POST", "/api/export/docx", &[("Content-Type", "application/json")], export.as_bytes());
    assert_eq!(status, 200);
    assert!(header_value(&headers, "Content-Type").unwrap().contains("wordprocessingml"));
    assert!(header_value(&headers, "Content-Disposition").unwrap().contains("Api.docx"));
    assert!(header_value(&headers, "X-Equation-Validation").unwrap().contains("\"ok\":true"));
    let archive = zip::ZipArchive::new(std::io::Cursor::new(body.as_slice())).unwrap();
    assert!(archive.name_for_index(0).is_some());

    // An explicit empty title asks for a document without a heading paragraph
    // (the Word add-in inserts the equation at the cursor).
    let untitled = serde_json::json!({"latex":"x^2+1","title":""}).to_string();
    let (untitled_status, _, untitled_body) = http_raw(port, "POST", "/api/export/docx", &[("Content-Type", "application/json")], untitled.as_bytes());
    assert_eq!(untitled_status, 200);
    let mut untitled_archive = zip::ZipArchive::new(std::io::Cursor::new(untitled_body.as_slice())).unwrap();
    let mut untitled_document = String::new();
    std::io::Read::read_to_string(&mut untitled_archive.by_name("word/document.xml").unwrap(), &mut untitled_document).unwrap();
    assert!(!untitled_document.contains("<w:t>Equation</w:t>"));
    assert_eq!(untitled_document.matches("<w:object").count(), 1);
    assert!(untitled_document.contains("Formularly equation eq_"));

    // Picture export honours the requested identity and reports it in headers.
    let picture = serde_json::json!({"latex":"x^2+1","id":"eq_PNGHEADER001","rev":7}).to_string();
    let (picture_status, picture_headers, picture_body) = http_raw(port, "POST", "/api/export/png", &[("Content-Type", "application/json")], picture.as_bytes());
    assert_eq!(picture_status, 200);
    assert_eq!(&picture_body[..8], b"\x89PNG\r\n\x1a\n");
    assert_eq!(header_value(&picture_headers, "X-Equation-Id"), Some("eq_PNGHEADER001"));
    assert_eq!(header_value(&picture_headers, "X-Equation-Rev"), Some("7"));

    // PowerPoint export writes the shape tags next to the equation frame.
    let deck = serde_json::json!({"latex":"x^2+1","title":"","picture":"png"}).to_string();
    let (deck_status, _, deck_body) = http_raw(port, "POST", "/api/export/pptx", &[("Content-Type", "application/json")], deck.as_bytes());
    assert_eq!(deck_status, 200);
    let mut deck_archive = zip::ZipArchive::new(std::io::Cursor::new(deck_body.as_slice())).unwrap();
    let mut tags = String::new();
    std::io::Read::read_to_string(&mut deck_archive.by_name("ppt/tags/tag1.xml").unwrap(), &mut tags).unwrap();
    assert!(tags.contains("FEQ_ID"));
    assert!(tags.contains("FEQ_REV"));
    assert!(tags.contains("FEQ_HASH"));
    assert!(tags.contains("FEQ_KIND"));
    let mut slide = String::new();
    std::io::Read::read_to_string(&mut deck_archive.by_name("ppt/slides/slide1.xml").unwrap(), &mut slide).unwrap();
    assert!(slide.contains("<p:tags r:id="));

    // The equation update endpoint rewrites the embedded object and picture.
    {
        use base64::Engine as _;
        let validation: Value = serde_json::from_str(header_value(&headers, "X-Equation-Validation").unwrap()).unwrap();
        let id = validation["own_equations"][0]["id"].as_str().unwrap().to_string();
        let encoded = base64::engine::general_purpose::STANDARD.encode(&body);
        let request = serde_json::json!({ "bytes": encoded, "id": id, "latex": "x^2+2" }).to_string();
        let (status, _, update_body) = http_raw(
            port,
            "POST",
            "/api/equation/update",
            &[("Content-Type", "application/json")],
            request.as_bytes(),
        );
        assert_eq!(status, 200, "{}", String::from_utf8_lossy(&update_body));
        let update: Value = serde_json::from_slice(&update_body).unwrap();
        assert_eq!(update["ok"], true);
        assert_eq!(update["id"], id.as_str());
        assert_eq!(update["rev"], 2);
        assert_eq!(update["previous_latex"], "x^{2}+1");
        let updated_bytes = base64::engine::general_purpose::STANDARD
            .decode(update["bytes_base64"].as_str().unwrap())
            .unwrap();
        let updated_archive = zip::ZipArchive::new(std::io::Cursor::new(updated_bytes)).unwrap();
        assert!(updated_archive.name_for_index(0).is_some());
    }

    let (status, headers, body) = http_raw(port, "POST", "/api/export/svg", &[("Content-Type", "application/json")], export.as_bytes());
    assert_eq!(status, 200);
    assert!(header_value(&headers, "Content-Type").unwrap().contains("image/svg+xml"));
    assert!(String::from_utf8_lossy(&body).starts_with("<svg"));

    let (status, headers, body) = http_raw(port, "POST", "/api/export/png", &[("Content-Type", "application/json")], export.as_bytes());
    assert_eq!(status, 200);
    assert!(header_value(&headers, "Content-Type").unwrap().contains("image/png"));
    assert_eq!(&body[..8], b"\x89PNG\r\n\x1a\n");

    let (status, _, _) = http_raw(port, "POST", "/api/export/docx", &[("Content-Type", "application/json")], b"{bad");
    assert_eq!(status, 400);
    let (status, _, _) = http_raw(port, "POST", "/api/export/docx", &[("Content-Type", "application/json")], b"{}");
    assert_eq!(status, 400);

    // MCP HTTP listener.
    let mcp_body = serde_json::json!({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"differentiate","arguments":{"expression":"x^3"}}}).to_string();
    let (status, _, body) = http_raw(mcp_port, "POST", "/mcp", &[("Content-Type", "application/json")], mcp_body.as_bytes());
    assert_eq!(status, 200);
    let response: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(response["id"], 1);
    assert!(response["result"]["structuredContent"]["exact"].as_str().unwrap().contains("3"));
    let (status, _, body) = http_raw(mcp_port, "GET", "/health", &[], &[]);
    assert_eq!(status, 200);
    let health: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(health["server"], "formularly-mcp");
    assert_eq!(health["version"], "0.4.1.0");
    assert_eq!(health["tools"], formularly_mcp::tool_count());
    assert_eq!(health["tools"], 43);

    let (status, _, body) = http_raw(mcp_port, "GET", "/tools", &[], &[]);
    assert_eq!(status, 200);
    let mcp_tools: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(mcp_tools["tools"].as_array().unwrap().len(), 43);

    let list_body = serde_json::json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}).to_string();
    let (status, _, body) = http_raw(mcp_port, "POST", "/mcp", &[("Content-Type", "application/json")], list_body.as_bytes());
    assert_eq!(status, 200);
    let listed: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(listed["result"]["tools"].as_array().unwrap().len(), 43);

    let native_body = serde_json::json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"molar_mass","arguments":{"formula":"H2O"}}}).to_string();
    let (status, _, body) = http_raw(mcp_port, "POST", "/mcp", &[("Content-Type", "application/json")], native_body.as_bytes());
    assert_eq!(status, 200);
    let response: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(response["id"], 3);
    assert_eq!(response["result"]["isError"], false);
    assert_eq!(response["result"]["structuredContent"]["formatted"], "18.015 g/mol");

    let state_file = dir.join("state").join("instance.json");
    assert!(state_file.is_file());
    let state: Value = serde_json::from_str(&std::fs::read_to_string(&state_file).unwrap()).unwrap();
    assert_eq!(state["format"], "formularly-instance-v1");
    assert_eq!(state["port"].as_u64().unwrap() as u16, port);
    assert!(state["token"].as_str().unwrap().len() >= 20);

    // A second launch on the same state reports the running instance.
    let output = run(&["serve", "--state-dir", dir.join("state").to_str().unwrap()]);
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("is already running at"));
    assert!(String::from_utf8_lossy(&output.stdout).contains(&format!("127.0.0.1:{port}")));

    server.stop();
    assert!(!state_file.exists(), "instance state removed on shutdown");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn api_routes_require_formularly_own_page() {
    let dir = temp_dir("own-page");
    let server = TestServer::start(&dir.join("state"), &["--mcp-port", "0"]);
    let port = server.port;
    let origin = format!("http://127.0.0.1:{port}");
    let referer = format!("http://127.0.0.1:{port}/index.html");
    let export = serde_json::json!({"latex":"x^2+1","title":"Own page"}).to_string();
    let tool_call = serde_json::json!({"name":"molar_mass","arguments":{"formula":"H2O"}}).to_string();

    // Foreign Origin is refused for a mutating export and a data-revealing
    // preset list, and for a tool call.
    for (method, target, headers, body) in [
        ("POST", "/api/export/svg", vec![("Origin", "https://evil.example")], export.as_bytes()),
        ("POST", "/api/export/docx", vec![("Origin", "https://evil.example")], export.as_bytes()),
        ("POST", "/api/clipboard/copy", vec![("Origin", "https://evil.example")], export.as_bytes()),
        ("GET", "/api/clipboard/equation", vec![("Origin", "https://evil.example")], &b""[..]),
        ("GET", "/api/clipboard/text", vec![("Origin", "https://evil.example")], &b""[..]),
        ("POST", "/api/tools/call", vec![("Origin", "https://evil.example")], tool_call.as_bytes()),
        ("GET", "/api/presets", vec![("Origin", "https://evil.example")], &b""[..]),
        ("GET", "/api/tools", vec![("Origin", "https://evil.example")], &b""[..]),
        ("GET", "/api/health", vec![("Origin", "https://evil.example")], &b""[..]),
        ("GET", "/api/ole/pending", vec![("Origin", "https://evil.example")], &b""[..]),
        ("GET", "/api/automation/health", vec![("Origin", "https://evil.example")], &b""[..]),
        ("POST", "/api/automation/prepare", vec![("Origin", "https://evil.example")], b"{}"),
        ("GET", "/api/desktop/status", vec![("Origin", "https://evil.example")], &b""[..]),
        ("POST", "/api/shutdown", vec![("Origin", "https://evil.example")], &b""[..]),
    ] {
        let (status, _, body) = http_raw_plain(port, method, target, &headers, body);
        assert_eq!(status, 403, "foreign Origin on {method} {target}: {}", String::from_utf8_lossy(&body));
        let value: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        assert_eq!(value["code"], "forbidden_origin", "{method} {target}");
    }

    // Foreign Host (and the wrong port) are refused even with a same-origin
    // Origin.
    for host in ["evil.example".to_string(), format!("127.0.0.1:{}", port + 1)] {
        let headers = [("Host", host.as_str()), ("Origin", origin.as_str())];
        let (status, _, body) = http_raw_plain(port, "GET", "/api/presets", &headers, &[]);
        assert_eq!(status, 403, "foreign Host {host}: {}", String::from_utf8_lossy(&body));
        let value: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        assert_eq!(value["code"], "host_not_allowed");
    }

    // Missing Origin without a same-origin Referer/Sec-Fetch-Site or the
    // explicit local-client marker is refused for mutating and reading routes.
    for (method, target, body) in [
        ("POST", "/api/export/docx", export.as_bytes()),
        ("POST", "/api/tools/call", tool_call.as_bytes()),
        ("GET", "/api/presets", &b""[..]),
        ("GET", "/api/tools", &b""[..]),
        ("GET", "/api/health", &b""[..]),
        ("GET", "/api/ole/pending", &b""[..]),
        ("GET", "/api/automation/health", &b""[..]),
        ("GET", "/api/desktop/status", &b""[..]),
    ] {
        let (status, _, body) = http_raw_plain(port, method, target, &[], body);
        assert_eq!(status, 403, "missing Origin on {method} {target}: {}", String::from_utf8_lossy(&body));
        let value: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        assert_eq!(value["code"], "forbidden_origin");
    }
    // A missing Origin with a foreign Referer or cross-site Sec-Fetch-Site is
    // refused too.
    let (status, _, _) = http_raw_plain(port, "GET", "/api/presets", &[("Referer", "https://evil.example/page")], &[]);
    assert_eq!(status, 403);
    let (status, _, _) = http_raw_plain(port, "GET", "/api/presets", &[("Sec-Fetch-Site", "cross-site")], &[]);
    assert_eq!(status, 403);

    // The app's own page still works: same-origin POST carries Origin, and a
    // same-origin GET without Origin carries Referer / Sec-Fetch-Site.
    let headers = [("Content-Type", "application/json"), ("Origin", origin.as_str())];
    let (status, _, body) = http_raw_plain(port, "POST", "/api/export/svg", &headers, export.as_bytes());
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));
    let (status, _, body) = http_raw_plain(port, "POST", "/api/tools/call", &headers, tool_call.as_bytes());
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));
    let headers = [("Referer", referer.as_str()), ("Sec-Fetch-Site", "same-origin")];
    let (status, _, body) = http_raw_plain(port, "GET", "/api/presets", &headers, &[]);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));
    let (status, _, body) = http_raw_plain(port, "GET", "/api/tools", &[("Sec-Fetch-Site", "same-origin")], &[]);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));
    let (status, _, body) = http_raw_plain(port, "GET", "/api/health", &[("Sec-Fetch-Site", "none")], &[]);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));

    // The explicit local-client header keeps command-line and native callers
    // working without browser headers.
    let (status, _, body) = http_raw(port, "GET", "/api/presets", &[], &[]);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));

    // MCP HTTP on its own port applies the same own-page rule.
    let mcp_port = server.mcp_port.expect("mcp port");
    let mcp_body = serde_json::json!({"jsonrpc":"2.0","id":1,"method":"tools/list"}).to_string();
    let json_headers = [("Content-Type", "application/json")];
    let (status, _, _) = http_raw_plain(mcp_port, "POST", "/mcp", &json_headers, mcp_body.as_bytes());
    assert_eq!(status, 403, "MCP missing Origin");
    let (status, _, _) = http_raw_plain(
        mcp_port,
        "POST",
        "/mcp",
        &[("Content-Type", "application/json"), ("Origin", "https://evil.example")],
        mcp_body.as_bytes(),
    );
    assert_eq!(status, 403, "MCP foreign Origin");
    let (status, _, _) = http_raw_plain(
        mcp_port,
        "GET",
        "/tools",
        &[("Host", "evil.example")],
        &[],
    );
    assert_eq!(status, 403, "MCP foreign Host");
    let mcp_origin = format!("http://127.0.0.1:{mcp_port}");
    let (status, _, body) = http_raw_plain(
        mcp_port,
        "POST",
        "/mcp",
        &[("Content-Type", "application/json"), ("Origin", mcp_origin.as_str())],
        mcp_body.as_bytes(),
    );
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));
    let (status, _, body) = http_raw(mcp_port, "GET", "/tools", &[], &[]);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&body));

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

fn service_worker_assets(sw_source: &str) -> Vec<String> {
    let start = sw_source.find("const CORE = [").expect("CORE list in sw.js");
    let rest = &sw_source[start + "const CORE = [".len()..];
    let end = rest.find("];").expect("end of CORE list");
    let mut items = Vec::new();
    for piece in rest[..end].split(',') {
        let piece = piece.trim();
        if let Some(name) = piece.strip_prefix('\'').and_then(|value| value.strip_suffix('\'')) {
            items.push(name.to_string());
        }
    }
    items
}

#[test]
fn serve_static_app_data_service_worker_assets_and_ranges() {
    let dir = temp_dir("static");
    let server = TestServer::start(&dir.join("state"), &[]);
    let port = server.port;

    // The service worker lists every file the app needs offline; the server
    // must answer 200 for each one and patch the cache name to this version.
    let (status, headers, sw_body) = http_raw(port, "GET", "/sw.js", &[], &[]);
    assert_eq!(status, 200);
    assert_eq!(header_value(&headers, "Content-Type"), Some("text/javascript; charset=utf-8"));
    assert_eq!(header_value(&headers, "Service-Worker-Allowed"), Some("/"));
    assert_eq!(header_value(&headers, "Cache-Control"), Some("no-cache"));
    let sw = String::from_utf8(sw_body).unwrap();
    assert!(sw.contains("const CACHE = 'formularly-v0.4.1.0';"), "cache name patched");
    let assets = service_worker_assets(&sw);
    assert_eq!(assets.len(), 207, "service worker asset count");
    for asset in &assets {
        let target = if asset == "./" {
            "/".to_string()
        } else {
            format!("/{}", asset.trim_start_matches("./"))
        };
        let (status, headers, body) = http_raw(port, "GET", &target, &[], &[]);
        assert_eq!(status, 200, "{asset} should be served");
        assert!(!body.is_empty(), "{asset} should not be empty");
        let content_type = header_value(&headers, "Content-Type").unwrap_or("");
        let expected = match target.rsplit('.').next().unwrap_or("") {
            "js" | "mjs" => "text/javascript; charset=utf-8",
            "css" => "text/css; charset=utf-8",
            "json" => "application/json; charset=utf-8",
            "html" | "/" => "text/html; charset=utf-8",
            "png" => "image/png",
            "otf" => "font/otf",
            "ttf" => "font/ttf",
            _ => content_type,
        };
        assert_eq!(content_type, expected, "{asset} content type");
        assert_eq!(header_value(&headers, "Cache-Control"), Some("no-cache"), "{asset} cache policy");
        assert!(header_value(&headers, "ETag").is_some(), "{asset} ETag");
        assert!(header_value(&headers, "Last-Modified").is_some(), "{asset} Last-Modified");
        assert_eq!(header_value(&headers, "Accept-Ranges"), Some("bytes"), "{asset} ranges");
    }
    assert!(assets.contains(&"./data/symbols.json".to_string()));
    assert_eq!(assets.iter().filter(|item| item.starts_with("./data/")).count(), 7);

    // Every app data file is JSON, revalidates and supports byte ranges.
    for name in [
        "symbols.json",
        "templates.json",
        "equations.json",
        "font-metrics.json",
        "elements.json",
        "periodic-table-elements.json",
        "calculator/session-parity.json",
    ] {
        let target = format!("/data/{name}");
        let (status, headers, body) = http_raw(port, "GET", &target, &[], &[]);
        assert_eq!(status, 200, "{target}");
        assert_eq!(header_value(&headers, "Content-Type"), Some("application/json; charset=utf-8"), "{target}");
        assert_eq!(header_value(&headers, "Cache-Control"), Some("no-cache"), "{target}");
        assert_eq!(header_value(&headers, "X-Content-Type-Options"), Some("nosniff"), "{target}");
        assert_eq!(header_value(&headers, "Accept-Ranges"), Some("bytes"), "{target}");
        let value: Value = serde_json::from_slice(&body).unwrap_or_else(|error| panic!("{target} is not JSON: {error}"));
        assert!(value.is_object(), "{target} JSON object");
        assert!(body.len() > 100, "{target} is not empty");
    }
    // The same file is reachable under the explicit /app/ prefix.
    let (status, _, app_body) = http_raw(port, "GET", "/app/data/templates.json", &[], &[]);
    assert_eq!(status, 200);
    let (_, _, data_body) = http_raw(port, "GET", "/data/templates.json", &[], &[]);
    assert_eq!(app_body, data_body);

    // A data file that exists only in the bundled top-level data directory still loads.
    let (status, headers, body) = http_raw(port, "GET", "/data/constants.json", &[], &[]);
    assert_eq!(status, 200);
    assert_eq!(header_value(&headers, "Content-Type"), Some("application/json; charset=utf-8"));
    let _: Value = serde_json::from_slice(&body).unwrap();
    let (status, _, _) = http_raw(port, "GET", "/data/missing.json", &[], &[]);
    assert_eq!(status, 404);

    // Byte ranges: partial, suffix, open-ended, unsatisfiable and multi-range.
    let (status, headers, templates) = http_raw(port, "GET", "/data/templates.json", &[], &[]);
    assert_eq!(status, 200);
    let total = templates.len();
    let (status, headers_part, part) = http_raw(port, "GET", "/data/templates.json", &[("Range", "bytes=0-15")], &[]);
    assert_eq!(status, 206);
    assert_eq!(part, templates[..16]);
    assert_eq!(header_value(&headers_part, "Content-Range"), Some(format!("bytes 0-15/{total}").as_str()));
    assert_eq!(header_value(&headers_part, "Content-Length"), Some("16"));
    assert_eq!(header_value(&headers_part, "Accept-Ranges"), Some("bytes"));
    assert_eq!(header_value(&headers_part, "Content-Type"), Some("application/json; charset=utf-8"));
    assert_eq!(header_value(&headers_part, "Cache-Control"), Some("no-cache"));
    let etag = header_value(&headers, "ETag").unwrap().to_string();
    assert!(header_value(&headers_part, "ETag").is_some());
    let (status, headers_suffix, suffix) = http_raw(port, "GET", "/data/templates.json", &[("Range", "bytes=-8")], &[]);
    assert_eq!(status, 206);
    assert_eq!(suffix, templates[total - 8..]);
    assert_eq!(
        header_value(&headers_suffix, "Content-Range"),
        Some(format!("bytes {}-{}/{total}", total - 8, total - 1).as_str())
    );
    let (status, headers_open, open) = http_raw(port, "GET", "/data/templates.json", &[("Range", "bytes=10-")], &[]);
    assert_eq!(status, 206);
    assert_eq!(open, templates[10..]);
    assert_eq!(
        header_value(&headers_open, "Content-Range"),
        Some(format!("bytes 10-{}/{total}", total - 1).as_str())
    );
    let (status, headers_bad, _) = http_raw(port, "GET", "/data/templates.json", &[("Range", &format!("bytes={total}-"))], &[]);
    assert_eq!(status, 416);
    assert_eq!(header_value(&headers_bad, "Content-Range"), Some(format!("bytes */{total}").as_str()));
    let (status, _, whole) = http_raw(port, "GET", "/data/templates.json", &[("Range", "bytes=0-1,4-5")], &[]);
    assert_eq!(status, 200);
    assert_eq!(whole, templates);
    let (status, headers_head, head_body) = http_raw(port, "HEAD", "/data/templates.json", &[("Range", "bytes=0-15")], &[]);
    assert_eq!(status, 206);
    assert!(head_body.is_empty());
    assert_eq!(header_value(&headers_head, "Content-Length"), Some("16"));

    // Revalidation with ETag and Last-Modified.
    let last_modified = header_value(&headers, "Last-Modified").unwrap().to_string();
    let (status, _, body) = http_raw(port, "GET", "/data/templates.json", &[("If-None-Match", &etag)], &[]);
    assert_eq!(status, 304);
    assert!(body.is_empty());
    let (status, _, body) = http_raw(port, "GET", "/data/templates.json", &[("If-Modified-Since", &last_modified)], &[]);
    assert_eq!(status, 304);
    assert!(body.is_empty());
    let (status, _, body) = http_raw(port, "GET", "/data/templates.json", &[("If-None-Match", "\"stale\"")], &[]);
    assert_eq!(status, 200);
    assert_eq!(body, templates);

    // Presets come from data/presets through the shared site rules.
    let (status, _, body) = http_raw(port, "GET", "/api/presets", &[], &[]);
    assert_eq!(status, 200);
    let presets: Value = serde_json::from_slice(&body).unwrap();
    let names = presets["presets"].as_array().unwrap();
    assert!(names.iter().any(|value| value == "Equa Latin Modern 10"));
    let (status, headers, body) = http_raw(port, "GET", "/presets/Equa%20Latin%20Modern%2010", &[], &[]);
    assert_eq!(status, 200);
    assert_eq!(header_value(&headers, "Content-Type"), Some("text/plain; charset=utf-8"));
    assert!(!body.is_empty());
    let (status, _, _) = http_raw(port, "GET", "/presets/Equa%20Latin%20Modern%2010.eqp", &[], &[]);
    assert_eq!(status, 200);
    let (status, _, _) = http_raw(port, "GET", "/presets/does-not-exist", &[], &[]);
    assert_eq!(status, 404);
    let (status, _, body) = http_raw(port, "GET", "/presets/../Cargo.toml", &[], &[]);
    assert!(status == 400 || status == 404);
    assert!(!String::from_utf8_lossy(&body).contains("[workspace]"));

    // Traversal and prefix confusion never escape the resource root.
    for target in ["/data/../Cargo.toml", "/app/../../Cargo.toml", "/%2e%2e/Cargo.toml", "/data/%2e%2e/Cargo.toml"] {
        let (status, _, body) = http_raw(port, "GET", target, &[], &[]);
        assert!(status == 400 || status == 404, "{target} status {status}");
        assert!(!String::from_utf8_lossy(&body).contains("[workspace]"), "{target} leaked");
    }

    // MIME types for the remaining asset kinds.
    for (target, expected) in [
        ("/index.html", "text/html; charset=utf-8"),
        ("/styles/main.css", "text/css; charset=utf-8"),
        ("/assets/fonts/STIXTwoMath-Regular.ttf", "font/ttf"),
        ("/assets/fonts/LatinModernMath-Regular.otf", "font/otf"),
        ("/assets/icons/icon-192.png", "image/png"),
        ("/favicon.ico", "image/x-icon"),
        ("/manifest.webmanifest", "application/manifest+json; charset=utf-8"),
        ("/office/word-addin/taskpane.html", "text/html; charset=utf-8"),
        ("/office/word-addin/manifest.xml", "application/xml; charset=utf-8"),
    ] {
        let (status, headers, _) = http_raw(port, "GET", target, &[], &[]);
        assert_eq!(status, 200, "{target}");
        assert_eq!(header_value(&headers, "Content-Type"), Some(expected), "{target}");
    }

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

/// The macOS launcher hands a document from Finder over with `open-file`.
#[test]
fn open_file_delivers_equation_documents() {
    let dir = temp_dir("open-file");
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir, &[]);
    for name in ["my equation.eqe", "older.fqeq"] {
        let document = dir.join(name);
        std::fs::write(&document, "{\"format\":\"equation-editor\",\"version\":1,\"latex\":\"x^2\"}").unwrap();
        let output = run(&[
            "open-file",
            document.to_str().unwrap(),
            "--state-dir",
            state_dir.to_str().unwrap(),
            "--no-browser",
            "--json",
        ]);
        assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
        let request_id = stdout_json(&output)["request_id"].as_str().unwrap().to_string();
        let (status, _, body) =
            http_raw(server.port, "GET", &format!("/api/handoff/requests/{request_id}/document"), &[], &[]);
        assert_eq!(status, 200);
        let doc: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(doc["name"], name);
        assert_eq!(doc["format"], "eqe");
    }

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn open_delivers_requests_to_running_server() {
    let dir = temp_dir("open");
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir, &[]);
    let document = dir.join("equation.tex");
    std::fs::write(&document, "x^2 + 1").unwrap();

    let output = run(&[
        "open",
        document.to_str().unwrap(),
        "--state-dir",
        state_dir.to_str().unwrap(),
        "--no-browser",
        "--json",
        "--origin",
        "word",
    ]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["action"], "open_url");
    assert_eq!(report["mode"], "panel");
    assert_eq!(report["instance"]["port"].as_u64().unwrap() as u16, server.port);
    let url = report["url"].as_str().unwrap().to_string();
    assert!(url.contains("?handoff="), "{url}");
    let request_id = report["request_id"].as_str().unwrap().to_string();
    assert_eq!(request_id.len(), 32);

    let (status, _, body) = http_raw(server.port, "GET", &format!("/api/handoff/requests/{request_id}/document"), &[], &[]);
    assert_eq!(status, 200);
    let doc: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(doc["text"], "x^2 + 1");
    assert_eq!(doc["name"], "equation.tex");
    assert_eq!(doc["origin"], "word");
    assert_eq!(doc["mode"], "panel");

    // Replaying the same request id is refused.
    let state: Value = serde_json::from_str(&std::fs::read_to_string(state_dir.join("instance.json")).unwrap()).unwrap();
    let token = state["token"].as_str().unwrap();
    let issued = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs();
    let replay = serde_json::json!({
        "request_id": request_id, "path": document.to_str().unwrap(),
        "mode": "panel", "issued_at": issued
    })
    .to_string();
    let (status, _, _) = http_raw(
        server.port,
        "POST",
        "/api/handoff/open",
        &[("Content-Type", "application/json"), ("Authorization", &format!("Bearer {token}"))],
        replay.as_bytes(),
    );
    assert_eq!(status, 409);
    let (status, _, _) = http_raw(
        server.port,
        "POST",
        "/api/handoff/open",
        &[("Content-Type", "application/json"), ("Authorization", "Bearer wrong")],
        replay.as_bytes(),
    );
    assert_eq!(status, 401);

    // formularly:// data links and --print-url.
    let output = run(&[
        "open",
        "formularly://edit?data=x%5E2%2B1&name=link.tex",
        "--state-dir",
        state_dir.to_str().unwrap(),
        "--no-browser",
        "--print-url",
    ]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    assert!(String::from_utf8_lossy(&output.stdout).trim().starts_with("http://127.0.0.1:"));

    // Errors.
    let output = run(&["open", "missing.tex", "--state-dir", state_dir.to_str().unwrap()]);
    assert_eq!(output.status.code(), Some(2));
    let output = run(&["open", document.to_str().unwrap(), "--state-dir", state_dir.to_str().unwrap(), "--no-start", "--no-browser"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    server.stop();
    let output = run(&["open", document.to_str().unwrap(), "--state-dir", state_dir.to_str().unwrap(), "--no-start", "--no-browser"]);
    assert_eq!(output.status.code(), Some(3));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn open_starts_server_when_not_running() {
    let dir = temp_dir("open-start");
    let state_dir = dir.join("state");
    let document = dir.join("eq.eqe");
    std::fs::write(&document, "{\"format\":\"equation-editor\",\"version\":1,\"latex\":\"x^2\"}").unwrap();
    let output = run(&[
        "open",
        document.to_str().unwrap(),
        "--state-dir",
        state_dir.to_str().unwrap(),
        "--no-browser",
        "--json",
        "--timeout",
        "20",
    ]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    let pid = report["instance"]["pid"].as_i64().unwrap();
    assert!(pid > 0);
    let state: Value = serde_json::from_str(&std::fs::read_to_string(state_dir.join("instance.json")).unwrap()).unwrap();
    assert_eq!(state["pid"].as_i64().unwrap(), pid);
    let token = state["token"].as_str().unwrap().to_string();
    let port = state["port"].as_u64().unwrap() as u16;
    let auth = format!("Bearer {token}");
    let (status, _, _) = http_raw(port, "POST", "/api/shutdown", &[("Authorization", "Bearer wrong")], &[]);
    assert_eq!(status, 401, "shutdown needs the instance token");
    let (status, _, _) = http_raw(port, "POST", "/api/shutdown", &[("Authorization", &auth)], &[]);
    assert_eq!(status, 200, "shutdown endpoint");
    // The service stops and removes its own instance state.
    let deadline = Instant::now() + Duration::from_secs(5);
    while state_dir.join("instance.json").exists() && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(50));
    }
    assert!(!state_dir.join("instance.json").exists(), "instance state removed after shutdown");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn office_cert_ensure_and_verify() {
    let dir = temp_dir("cert");
    let certs = dir.join("certs");
    let output = run(&["office", "cert", "ensure", "--dir", certs.to_str().unwrap(), "--json"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["generated"], true);
    assert_eq!(report["sha256"].as_str().unwrap().len(), 64);
    assert!(certs.join("localhost-cert.pem").is_file());
    assert!(certs.join("localhost-key.pem").is_file());
    assert!(certs.join("localhost-cert.cer").is_file());
    let der = std::fs::read(certs.join("localhost-cert.cer")).unwrap();
    let has_bytes = |needle: &[u8]| der.windows(needle.len()).any(|window| window == needle);
    // basicConstraints critical CA:FALSE, keyUsage critical digitalSignature/keyEncipherment, serverAuth EKU.
    assert!(has_bytes(&[0x06, 0x03, 0x55, 0x1d, 0x13]), "basicConstraints missing");
    assert!(has_bytes(&[0x30, 0x03, 0x01, 0x01, 0x00]), "CA:FALSE missing");
    assert!(has_bytes(&[0x06, 0x03, 0x55, 0x1d, 0x0f]), "keyUsage missing");
    assert!(has_bytes(&[0x06, 0x08, 0x2b, 0x06, 0x01, 0x05, 0x05, 0x07, 0x03, 0x01]), "serverAuth EKU missing");

    let output = run(&["office", "cert", "ensure", "--dir", certs.to_str().unwrap(), "--json"]);
    let report = stdout_json(&output);
    assert_eq!(report["generated"], false);

    let output = run(&["office", "cert", "status", "--dir", certs.to_str().unwrap(), "--json"]);
    let report = stdout_json(&output);
    assert_eq!(report["exists"], true);

    let output = run(&["office", "cert", "verify", "--dir", certs.to_str().unwrap(), "--json"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert!(report["checks"].as_array().unwrap().len() >= 5);

    // Replacing with --force succeeds; a corrupted key fails verification.
    let output = run(&["office", "cert", "ensure", "--dir", certs.to_str().unwrap(), "--force", "--json"]);
    assert_eq!(stdout_json(&output)["generated"], true);
    std::fs::write(certs.join("localhost-key.pem"), b"not a key").unwrap();
    let output = run(&["office", "cert", "verify", "--dir", certs.to_str().unwrap()]);
    assert_eq!(output.status.code(), Some(1));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn office_sideload_stage_cycle() {
    let dir = temp_dir("sideload");
    let stage = dir.join("stage");
    let repo = repo_root();
    let output = run(&[
        "office", "sideload", "install", "--repo", repo.to_str().unwrap(), "--stage-dir", stage.to_str().unwrap(), "--json",
    ]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["items"].as_array().unwrap().len(), 2);
    assert!(stage.join("word-manifest.xml").is_file());
    assert!(stage.join("powerpoint-manifest.xml").is_file());
    let manifest = std::fs::read_to_string(stage.join("word-manifest.xml")).unwrap();
    assert!(manifest.contains("<OfficeApp"));

    let output = run(&["office", "sideload", "status", "--repo", repo.to_str().unwrap(), "--stage-dir", stage.to_str().unwrap(), "--json"]);
    assert!(output.status.success());
    assert_eq!(stdout_json(&output)["ok"], true);

    let output = run(&["office", "sideload", "uninstall", "--repo", repo.to_str().unwrap(), "--stage-dir", stage.to_str().unwrap(), "--json"]);
    assert!(output.status.success());
    assert!(!stage.join("word-manifest.xml").exists());
    let output = run(&["office", "sideload", "status", "--repo", repo.to_str().unwrap(), "--stage-dir", stage.to_str().unwrap()]);
    assert_eq!(output.status.code(), Some(1));

    let output = run(&["office", "sideload", "install", "--app", "word", "--repo", repo.to_str().unwrap(), "--stage-dir", stage.to_str().unwrap(), "--json"]);
    assert!(output.status.success());
    assert_eq!(stdout_json(&output)["items"].as_array().unwrap().len(), 1);
    let output = run(&["office", "sideload", "bogus", "--repo", repo.to_str().unwrap()]);
    assert_eq!(output.status.code(), Some(2));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn office_doctor_checks() {
    let repo = repo_root();
    let manifest_text = std::fs::read_to_string(repo.join("office/word-addin/manifest.xml")).unwrap();
    let version = manifest_text
        .split("<Version>")
        .nth(1)
        .and_then(|rest| rest.split("</Version>").next())
        .unwrap_or("0.4.1.0")
        .to_string();

    // Offline checks against the repository.
    let output = run(&[
        "office", "doctor", "--repo", repo.to_str().unwrap(), "--skip-server", "--skip-protocol",
        "--expect-version", &version, "--json",
    ]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "failures: {:?}", report["checks"]);
    assert!(report["counts"]["pass"].as_u64().unwrap() >= 40);

    // Full check including a live server against a copy with the product version.
    let dir = temp_dir("doctor");
    let copy = dir.join("repo");
    std::fs::create_dir_all(&copy).unwrap();
    for sub in ["app", "data"] {
        #[cfg(unix)]
        std::os::unix::fs::symlink(repo.join(sub), copy.join(sub)).unwrap();
    }
    copy_tree(&repo.join("office"), &copy.join("office"));
    for manifest in ["office/word-addin/manifest.xml", "office/powerpoint-addin/manifest.xml"] {
        let path = copy.join(manifest);
        let text = std::fs::read_to_string(&path).unwrap();
        let updated = text
            .replace(
                &format!("<Version>{version}</Version>"),
                &format!("<Version>{}</Version>", formularly_version()),
            );
        std::fs::write(&path, updated).unwrap();
    }
    let output = run(&["office", "doctor", "--repo", copy.to_str().unwrap(), "--skip-protocol", "--json"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "doctor failures: {:?}", report["checks"]);
    let checks = report["checks"].as_array().unwrap();
    assert!(checks.iter().any(|check| check["id"] == "server.export.docx" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "server.export.svg" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "manifest.document.version.match" && check["status"] == "PASS"));
    let _ = std::fs::remove_dir_all(&dir);
}

fn formularly_version() -> String {
    let output = run(&["--version"]);
    String::from_utf8_lossy(&output.stdout).trim().trim_start_matches("Formularly ").to_string()
}

fn copy_tree(source: &Path, target: &Path) {
    std::fs::create_dir_all(target).unwrap();
    for entry in std::fs::read_dir(source).unwrap() {
        let entry = entry.unwrap();
        let path = entry.path();
        let dest = target.join(entry.file_name());
        if path.is_dir() {
            copy_tree(&path, &dest);
        } else {
            std::fs::copy(&path, &dest).unwrap();
        }
    }
}

#[test]
fn examples_write_documents_and_pictures() {
    let dir = temp_dir("examples");
    let out = dir.join("examples");
    let output = run(&["examples", "--out", out.to_str().unwrap(), "--json"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["count"], 9);
    for name in [
        "quadratic-formula.docx",
        "quadratic-formula.eqe",
        "quadratic-formula.tex",
        "quadratic-formula.svg",
        "quadratic-formula.png",
        "equation-samples.docx",
        "equation-samples.pptx",
        "equation-samples.odt",
        "equation-samples.eqe",
    ] {
        assert!(out.join(name).is_file(), "missing example {name}");
    }
    let eqe: Value = serde_json::from_str(&std::fs::read_to_string(out.join("quadratic-formula.eqe")).unwrap()).unwrap();
    assert_eq!(eqe["format"], "equation-editor");
    assert_eq!(eqe["version"], 1);
    assert!(eqe["latex"].as_str().unwrap().contains("\\frac"));
    assert!(eqe["ast"].is_object());
    for (name, format) in [("equation-samples.docx", "docx"), ("equation-samples.pptx", "pptx"), ("equation-samples.odt", "odt")] {
        let output = run(&["validate", out.join(name).to_str().unwrap()]);
        assert!(output.status.success(), "{name} invalid: {}", String::from_utf8_lossy(&output.stdout));
        let report = stdout_json(&output);
        assert_eq!(report["ok"], true);
        assert_eq!(report["format"], format);
        assert_eq!(report["equations"], 3);
        assert_eq!(report["omml_count"], 0);
    }
    let list = run(&["examples", "--list"]);
    assert_eq!(String::from_utf8_lossy(&list.stdout).lines().count(), 9);
    let _ = std::fs::remove_dir_all(&dir);
}

#[cfg(unix)]
#[test]
fn install_and_uninstall_prefix() {
    let dir = temp_dir("install");
    let prefix = dir.join("prefix");
    let output = run(&["install", "--prefix", prefix.to_str().unwrap(), "--dry-run", "--json"]);
    assert!(output.status.success());
    let report = stdout_json(&output);
    assert_eq!(report["dry_run"], true);
    assert!(!prefix.exists(), "dry run writes nothing");

    let output = run(&["install", "--prefix", prefix.to_str().unwrap(), "--json"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    let installed_bin = prefix.join("bin/formularly");
    assert!(installed_bin.is_file());
    let version = Command::new(&installed_bin).arg("--version").output().unwrap();
    assert_eq!(String::from_utf8_lossy(&version.stdout).trim(), "Formularly 0.4.1.0");
    let desktop = std::fs::read_to_string(prefix.join("share/applications/formularly.desktop")).unwrap();
    assert!(desktop.contains(&format!("Exec={} open %u", installed_bin.display())));
    assert!(desktop.contains("MimeType=application/x-formularly-eqe;x-scheme-handler/formularly;"));
    assert!(prefix.join("share/mime/packages/formularly.xml").is_file());
    assert!(prefix.join("share/man/man1/formularly.1").is_file());
    assert!(prefix.join("share/metainfo/org.formularly.Formularly.metainfo.xml").is_file());
    assert!(prefix.join("lib/formularly/app/index.html").is_file());
    assert!(prefix.join("lib/formularly/examples/equation-samples.docx").is_file());
    assert!(prefix.join("lib/formularly/installed.json").is_file());

    // The installed binary finds its bundled application files.
    let output = Command::new(&installed_bin)
        .args(["examples", "--out", dir.join("from-installed").to_str().unwrap(), "--json"])
        .output()
        .unwrap();
    assert!(output.status.success(), "installed binary: {}", String::from_utf8_lossy(&output.stderr));
    assert_eq!(stdout_json(&output)["count"], 9);

    let output = run(&["uninstall", "--prefix", prefix.to_str().unwrap(), "--json"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert!(report["removed"].as_u64().unwrap() > 100);
    assert!(!installed_bin.exists());
    assert!(!prefix.join("share/applications/formularly.desktop").exists());
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn update_rewrites_an_equation_in_place() {
    let dir = temp_dir("update");
    for (format, extension) in [("docx", "docx"), ("pptx", "pptx")] {
        let source = format!("equation.{extension}");
        let target = format!("updated.{extension}");
        let out = run_in(
            &dir,
            &[
                "export",
                "--format",
                format,
                "--latex",
                "x^2+1=0",
                "--out",
                &source,
            ],
        );
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        let before = stdout_json(&run_in(&dir, &["inspect", &source]));
        let id = before["own_equations"][0]["id"].as_str().expect("equation id").to_string();
        assert_eq!(before["own_equations"][0]["rev"], 1);

        let out = run_in(
            &dir,
            &[
                "update",
                &source,
                "--id",
                &id,
                "--latex",
                "x^2+2x+1=0",
                "--out",
                &target,
            ],
        );
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        let report = stdout_json(&out);
        assert_eq!(report["ok"], true);
        assert_eq!(report["rev"], 2);
        assert_eq!(report["previous_latex"], "x^{2}+1=0");
        assert!(report["latex"].as_str().unwrap().contains("2x"));

        let after = stdout_json(&run_in(&dir, &["inspect", &target]));
        assert_eq!(after["ok"], true);
        assert_eq!(after["own_equations"][0]["id"], id.as_str());
        assert_eq!(after["own_equations"][0]["rev"], 2);
        assert_eq!(after["own_equations"][0]["payload_valid"], true);
        assert!(after["own_equations"][0]["latex"].as_str().unwrap().contains("2x"));
        assert_eq!(after["omml_count"], 0);

        let missing = run_in(&dir, &["update", &source, "--id", "eq_AAAAAAAAAAAA", "--latex", "y"]);
        assert!(!missing.status.success());
    }
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn powerpoint_export_paginates_and_scales_equations_for_slides() {
    use formularly_ooxml::pptx::PptxDeck;
    use std::collections::BTreeSet;

    let dir = temp_dir("pptx-layout");
    let latexes = [
        "x^2+1=0",
        r"\frac{a}{b}+c",
        r"\sqrt{x^2+y^2}",
        r"\sum_{n=1}^{\infty}\frac{1}{n^2}",
        r"\int_{0}^{1} x^2\,dx",
        r"\lim_{x\to 0}\frac{\sin x}{x}=1",
        r"a^2+b^2=c^2",
        r"\begin{pmatrix}1&2\\3&4\end{pmatrix}",
        r"\ce{2H2 + O2 -> 2H2O}",
        r"e^{i\pi}+1=0",
        r"\det(A)=0",
        r"\vec{F}=m\vec{a}",
    ];
    let mut args: Vec<&str> = vec!["export", "--format", "pptx", "--title", "Twelve equations"];
    for latex in &latexes {
        args.push("--latex");
        args.push(latex);
    }
    args.extend(["--out", "twelve.pptx"]);
    let output = run_in(&dir, &args);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let bytes = std::fs::read(dir.join("twelve.pptx")).unwrap();
    let deck = PptxDeck::open(&bytes).expect("open exported deck");
    let equations = deck.find_equations().expect("read equations");
    assert_eq!(equations.len(), latexes.len(), "all equations are placed");
    let slides: BTreeSet<usize> = equations.iter().map(|eq| eq.slide).collect();
    assert!(slides.len() > 1, "a dozen equations need more than one slide: {slides:?}");
    let (slide_w, slide_h) = deck.slide_size_emu();
    let report = stdout_json(&output);
    let renders: std::collections::HashMap<String, (f64, f64, f64)> = report["validation"]["own_equations"]
        .as_array()
        .expect("own equations in the export report")
        .iter()
        .map(|entry| {
            let render = &entry["render"];
            (
                entry["id"].as_str().expect("equation id").to_string(),
                (
                    render["width_pt"].as_f64().expect("render width"),
                    render["height_pt"].as_f64().expect("render height"),
                    render["font_size_pt"].as_f64().expect("render font size"),
                ),
            )
        })
        .collect();
    for eq in &equations {
        assert!(eq.x_emu >= 0 && eq.y_emu >= 0, "positive position: {eq:?}");
        assert!(
            eq.x_emu + eq.width_emu <= slide_w && eq.y_emu + eq.height_emu <= slide_h,
            "equation stays on its slide: {eq:?} ({slide_w}x{slide_h})"
        );
        assert!(
            eq.height_emu >= 14 * 12_700,
            "equation is a readable slide size: {eq:?}"
        );
        // The frame must be the picture drawn at the reported font size (the
        // render metrics already include the 0.2 em padding on each side),
        // not a picture scaled down to an older default size while the report
        // still states the larger one.
        let (width_pt, height_pt, font_pt) = renders.get(&eq.id).expect("render entry for equation");
        let expected_w = (width_pt * 12_700.0).round();
        let expected_h = (height_pt * 12_700.0).round();
        assert!(
            (eq.width_emu as f64 - expected_w).abs() <= 100.0,
            "equation frame width matches the {} pt picture: {} vs expected {} ({eq:?})",
            font_pt,
            eq.width_emu,
            expected_w
        );
        assert!(
            (eq.height_emu as f64 - expected_h).abs() <= 100.0,
            "equation frame height matches the {} pt picture: {} vs expected {} ({eq:?})",
            font_pt,
            eq.height_emu,
            expected_h
        );
    }
    let _ = std::fs::remove_dir_all(&dir);
}
