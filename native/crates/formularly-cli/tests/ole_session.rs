//! End-to-end check of the editing round trip for embedded equation objects.
//!
//! A document written by the product's own exporter holds a `Formularly.Equation`
//! object. The object is decoded, an editing session directory is prepared the
//! way the OLE server does, and the application is started with
//! `--open-object <session>/equation.eqe --ole-session <session> --window`.
//! A scripted editor then acts as the browser editor over the local service
//! API: it claims the session, fetches the request, renders a new picture,
//! posts the result, and the test applies the result back to the object,
//! writes the streams and opens the updated equation again.

use formularly_ole::document::EquationDocument;
use formularly_ole::oleobject::{build_object_from_payload, parse_equation_object};
use formularly_ole::protocol::{OpenMode, PreviewKind};
use formularly_ole::session::{
    prepare_session, read_result, EditOutcome, EditRequest, EQUATION_FILE, PREVIEW_FILE,
    REQUEST_FILE, RESULT_FILE, RESULT_PREVIEW_FILE,
};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-ole-e2e-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

fn run(args: &[&str]) -> std::process::Output {
    Command::new(bin()).args(args).output().expect("run formularly")
}

struct TestServer {
    child: Child,
    port: u16,
    url: String,
    token: String,
}

impl TestServer {
    fn start(state_dir: &Path) -> TestServer {
        TestServer::start_with(state_dir, &[])
    }

    fn start_with(state_dir: &Path, extra: &[&str]) -> TestServer {
        let mut child = Command::new(bin())
            .args([
                "serve",
                "--port",
                "0",
                "--state-dir",
                state_dir.to_str().unwrap(),
                "--no-browser",
            ])
            .args(extra)
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("start server");
        let stdout = child.stdout.take().expect("server stdout");
        let (tx, rx) = std::sync::mpsc::channel::<String>();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        let deadline = Instant::now() + Duration::from_secs(20);
        let mut url = String::new();
        while Instant::now() < deadline && url.is_empty() {
            if let Ok(line) = rx.recv_timeout(Duration::from_millis(200)) {
                if let Some(start) = line.find("http://127.0.0.1:") {
                    let rest = &line[start..];
                    let after = "http://".len();
                    let end = rest[after..]
                        .find(|ch: char| ch == '/' || ch.is_whitespace())
                        .map(|index| index + after)
                        .unwrap_or(rest.len());
                    url = format!("{}/", &rest[..end]);
                }
            }
        }
        let port = url
            .trim_start_matches("http://127.0.0.1:")
            .trim_end_matches('/')
            .parse::<u16>()
            .unwrap_or_else(|_| panic!("server did not print a URL"));
        let state: Value = serde_json::from_str(
            &std::fs::read_to_string(state_dir.join("instance.json")).expect("instance state"),
        )
        .expect("instance json");
        let token = state["token"].as_str().expect("token").to_string();
        TestServer { child, port, url, token }
    }

    fn stop(mut self) {
        #[cfg(unix)]
        unsafe {
            libc::kill(self.child.id() as i32, libc::SIGTERM);
        }
        // Windows has no SIGTERM; the service stops through its own API.
        #[cfg(not(unix))]
        {
            let token = self.token.clone();
            let _ = api(self.port, "POST", "/api/shutdown", Some(&token), None);
        }
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            match self.child.try_wait() {
                Ok(Some(_)) => break,
                _ if Instant::now() > deadline => {
                    let _ = self.child.kill();
                    break;
                }
                _ => std::thread::sleep(Duration::from_millis(50)),
            }
        }
    }
}

/// A test that fails before `stop` must not leave its service running.
impl Drop for TestServer {
    fn drop(&mut self) {
        if matches!(self.child.try_wait(), Ok(None)) {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

fn api(
    port: u16,
    method: &str,
    target: &str,
    bearer: Option<&str>,
    body: Option<&Value>,
) -> (u16, Value) {
    let payload = body.map(|value| serde_json::to_vec(value).unwrap()).unwrap_or_default();
    let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect");
    stream.set_read_timeout(Some(Duration::from_secs(20))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(20))).unwrap();
    let mut head = format!("{method} {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\nAccept: application/json\r\n");
    if let Some(token) = bearer {
        head.push_str(&format!("Authorization: Bearer {token}\r\n"));
    }
    if body.is_some() {
        head.push_str("Content-Type: application/json; charset=utf-8\r\n");
        head.push_str(&format!("Content-Length: {}\r\n", payload.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes()).unwrap();
    if !payload.is_empty() {
        stream.write_all(&payload).unwrap();
    }
    stream.flush().unwrap();
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes).unwrap();
    let end = bytes
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap_or_else(|| panic!("incomplete response: {:?}", String::from_utf8_lossy(&bytes[..bytes.len().min(200)])));
    let head_text = String::from_utf8_lossy(&bytes[..end]).to_string();
    let status: u16 = head_text
        .split_whitespace()
        .nth(1)
        .and_then(|value| value.parse().ok())
        .expect("status line");
    let body = &bytes[end + 4..];
    let value: Value = serde_json::from_slice(body).unwrap_or(Value::Null);
    (status, value)
}

fn api_bytes(port: u16, method: &str, target: &str, body: Option<&Value>) -> (u16, Vec<u8>) {
    let payload = body.map(|value| serde_json::to_vec(value).unwrap()).unwrap_or_default();
    let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect");
    stream.set_read_timeout(Some(Duration::from_secs(20))).unwrap();
    let mut head = format!("{method} {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\n");
    if body.is_some() {
        head.push_str("Content-Type: application/json\r\n");
        head.push_str(&format!("Content-Length: {}\r\n", payload.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes()).unwrap();
    if !payload.is_empty() {
        stream.write_all(&payload).unwrap();
    }
    stream.flush().unwrap();
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes).unwrap();
    let end = bytes.windows(4).position(|window| window == b"\r\n\r\n").expect("response headers");
    let head_text = String::from_utf8_lossy(&bytes[..end]).to_string();
    let status: u16 = head_text.split_whitespace().nth(1).and_then(|value| value.parse().ok()).expect("status");
    (status, bytes[end + 4..].to_vec())
}

/// Decode the embedded object of the first equation in a document written by
/// `formularly export` and return it as an equation document.
fn document_from_export(path: &Path) -> (EquationDocument, String) {
    let file = std::fs::File::open(path).expect("open exported document");
    let mut archive = zip::ZipArchive::new(file).expect("zip archive");
    let mut object_name = None;
    for index in 0..archive.len() {
        let entry = archive.by_index(index).unwrap();
        let name = entry.name().to_string();
        if name.starts_with("word/embeddings/") && name.ends_with(".bin") {
            object_name = Some(name);
            break;
        }
    }
    let object_name = object_name.expect("exported document holds an embedded object");
    let mut object_bytes = Vec::new();
    archive.by_name(&object_name).unwrap().read_to_end(&mut object_bytes).unwrap();
    let object = parse_equation_object(&object_bytes, false).expect("parse embedded object");
    assert_eq!(object.compobj.as_ref().map(|c| c.progid.clone()).as_deref(), Some("Formularly.Equation"));
    let payload = object.payload.clone();
    let document = EquationDocument::from_parts(payload, object.preview.clone(), false).expect("equation document");
    (document, object_name)
}

/// The payload a browser editor produces for a newly typed equation: the
/// object fields with the editor's style and hash records.
fn editor_payload(base: &Value, latex: &str, rev: u64) -> Value {
    let mut payload = base.clone();
    let map = payload.as_object_mut().expect("payload object");
    map.insert("latex".to_string(), json!(latex));
    map.insert("rev".to_string(), json!(rev));
    map.insert("kind".to_string(), json!("display"));
    map.insert("source".to_string(), json!("editor"));
    map.insert("style".to_string(), json!({"fontSize": 12, "color": "#111827"}));
    map.insert(
        "metadata".to_string(),
        json!({"title": "Edited in Formularly", "description": ""}),
    );
    map.insert("assets".to_string(), json!({}));
    map.insert("extra".to_string(), json!({}));
    map.insert("hashes".to_string(), json!({"ast": "0", "semantic": "0", "format": "0", "payload": "0"}));
    if let Some(ast) = map.get_mut("ast").and_then(Value::as_object_mut) {
        ast.insert("style".to_string(), json!("display"));
    }
    map.remove("format_version");
    map.insert("version".to_string(), json!(1));
    payload
}

struct SessionProcess {
    child: Child,
}

impl SessionProcess {
    fn start(equation: &Path, session_dir: &Path, state_dir: &Path, extra: &[&str]) -> SessionProcess {
        let mut command = Command::new(bin());
        command
            .arg("--open-object")
            .arg(equation)
            .arg("--ole-session")
            .arg(session_dir)
            .arg("--state-dir")
            .arg(state_dir)
            .arg("--no-browser")
            .arg("--json")
            .args(extra)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        SessionProcess { child: command.spawn().expect("start session process") }
    }

    fn wait(mut self, timeout: Duration) -> (Option<i32>, String, String) {
        let deadline = Instant::now() + timeout;
        loop {
            match self.child.try_wait().unwrap() {
                Some(status) => {
                    let mut out = String::new();
                    let mut err = String::new();
                    if let Some(mut pipe) = self.child.stdout.take() {
                        let _ = pipe.read_to_string(&mut out);
                    }
                    if let Some(mut pipe) = self.child.stderr.take() {
                        let _ = pipe.read_to_string(&mut err);
                    }
                    return (status.code(), out, err);
                }
                None if Instant::now() > deadline => {
                    let _ = self.child.kill();
                    panic!("the session process did not finish in time");
                }
                None => std::thread::sleep(Duration::from_millis(40)),
            }
        }
    }
}

fn wait_for_pending(port: u16, timeout: Duration) -> Value {
    let deadline = Instant::now() + timeout;
    loop {
        let (status, value) = api(port, "GET", "/api/ole/pending", None, None);
        assert_eq!(status, 200);
        if let Some(list) = value["sessions"].as_array() {
            if let Some(first) = list.first() {
                return first.clone();
            }
        }
        if Instant::now() > deadline {
            panic!("no editing session became pending");
        }
        std::thread::sleep(Duration::from_millis(40));
    }
}

#[test]
fn an_open_editing_session_takes_any_number_of_updates_until_closed() {
    let dir = temp_dir("repeat-update");
    let docx = dir.join("sample.docx");
    let export = run(&["export", "--format", "docx", "--latex", "x = 1", "--out", docx.to_str().unwrap()]);
    assert!(export.status.success(), "export failed: {}", String::from_utf8_lossy(&export.stderr));
    let (document, _) = document_from_export(&docx);

    // The OLE server's own session: the server keeps waiting on this folder.
    let session_dir = dir.join("session");
    let request = EditRequest::from_document(&document, OpenMode::Window);
    let eqe = prepare_session(&session_dir, &request).unwrap();
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir);
    let session = SessionProcess::start(&eqe, &session_dir, &state_dir, &["--window", "--timeout", "60"]);
    let pending = wait_for_pending(server.port, Duration::from_secs(15));
    let session_id = pending["session_id"].as_str().expect("session id").to_string();
    let claim = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/claim"), None, Some(&json!({"client_id": "window-1"})));
    assert_eq!(claim.0, 200, "{}", claim.1);
    let (status, fetched) = api(server.port, "GET", &format!("/api/ole/sessions/{session_id}"), None, None);
    assert_eq!(status, 200, "{fetched}");

    // Three Updates in a row from the same open editor.
    for (rev, latex) in [(2u64, "x = 2"), (3, "x = 3"), (4, "x = 4")] {
        let payload = editor_payload(&fetched["request"]["payload"], latex, rev);
        let body = json!({ "status": "saved", "equation": payload, "keep_open": true });
        let (status, posted) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&body));
        assert_eq!(status, 200, "{latex}: {posted}");
        assert_eq!(posted["keep_open"], true, "{latex}: {posted}");
        // No final result yet: the session is still open for the next Update.
        assert!(!session_dir.join(RESULT_FILE).exists(), "{latex}: no final result while editing");
        let (status, again) = api(server.port, "GET", &format!("/api/ole/sessions/{session_id}"), None, None);
        assert_eq!(status, 200, "{latex}: the session stays available: {again}");
    }

    // The OLE server applies every update in the order it was sent.
    let updates = formularly_ole::session::take_updates(&session_dir);
    let sent: Vec<String> = updates
        .iter()
        .map(|outcome| match outcome {
            EditOutcome::Updated { payload, preview, .. } => {
                assert!(preview.is_some(), "each update carries its picture");
                payload["latex"].as_str().unwrap_or("").to_string()
            }
            other => panic!("unexpected update {other:?}"),
        })
        .collect();
    assert_eq!(sent, ["x = 2", "x = 3", "x = 4"]);

    // Closing the editor ends the session without changing the document again.
    let (status, closed) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&json!({"status": "closed"})));
    assert_eq!(status, 200, "{closed}");
    assert_eq!(read_result(&session_dir), Some(EditOutcome::Unchanged));
    let (code, stdout, stderr) = session.wait(Duration::from_secs(20));
    assert_eq!(code, Some(0), "stdout: {stdout}\nstderr: {stderr}");
    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn editing_session_round_trip_updates_the_object_and_reopens() {
    let dir = temp_dir("roundtrip");
    let docx = dir.join("sample.docx");
    let export = run(&[
        "export",
        "--format",
        "docx",
        "--latex",
        "E = mc^2",
        "--title",
        "Sample equation",
        "--out",
        docx.to_str().unwrap(),
    ]);
    assert!(export.status.success(), "export failed: {}", String::from_utf8_lossy(&export.stderr));

    let (document, object_name) = document_from_export(&docx);
    let original_id = document.id().to_string();
    let original_rev = document.rev();
    assert_eq!(original_rev, 1);
    let original_latex = document.latex().unwrap_or("").to_string();
    assert!(original_latex.contains("mc"), "unexpected exported latex: {original_latex:?}");
    assert!(object_name.ends_with(".bin"));
    let original_preview = document.preview().expect("exported object has a picture").to_vec();
    assert_eq!(PreviewKind::sniff(&original_preview), PreviewKind::Emf);

    // The OLE server writes the session files and starts the application.
    let session_dir = dir.join("session-1");
    let request = EditRequest::from_document(&document, OpenMode::Window);
    let eqe = prepare_session(&session_dir, &request).unwrap();
    assert_eq!(eqe.file_name().unwrap().to_string_lossy(), EQUATION_FILE);
    assert!(session_dir.join(REQUEST_FILE).is_file());
    assert_eq!(std::fs::read(session_dir.join(PREVIEW_FILE)).unwrap(), original_preview);

    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir);
    let session = SessionProcess::start(&eqe, &session_dir, &state_dir, &["--window", "--timeout", "30"]);

    // The editor window picks the session up from the pending list.
    let pending = wait_for_pending(server.port, Duration::from_secs(15));
    let session_id = pending["session_id"].as_str().expect("session id").to_string();
    assert_eq!(session_id.len(), 32);
    assert_eq!(pending["mode"], "window");
    assert_eq!(pending["equation_id"], original_id.as_str());
    assert_eq!(pending["rev"], 1);
    // A window-mode session is opened through its address, not the panel list.
    // The claim endpoint accepts it for the window that loaded the address.
    let claim = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/claim"), None, Some(&json!({"client_id": "window-1"})));
    assert_eq!(claim.0, 200, "{}", claim.1);
    assert_eq!(claim.1["mode"], "window");
    // A second window cannot claim the same session.
    let again = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/claim"), None, Some(&json!({"client_id": "window-2"})));
    assert_eq!(again.0, 409);
    assert_eq!(again.1["code"], "already_claimed");

    let (status, fetched) = api(server.port, "GET", &format!("/api/ole/sessions/{session_id}"), None, None);
    assert_eq!(status, 200, "{fetched}");
    assert_eq!(fetched["request"]["format"], "formularly-ole-session");
    assert_eq!(fetched["request"]["equationId"], original_id.as_str());
    assert_eq!(fetched["request"]["mode"], "window");
    assert_eq!(fetched["request"]["payload"]["latex"], original_latex.as_str());
    assert_eq!(fetched["equation"]["format"], "equation-editor");
    assert_eq!(fetched["equation"]["latex"], original_latex.as_str());
    assert_eq!(fetched["preview"]["kind"], "emf");
    let (status, preview_bytes) = api_bytes(server.port, "GET", &format!("/api/ole/sessions/{session_id}/preview"), None);
    assert_eq!(status, 200);
    assert_eq!(preview_bytes, original_preview);

    // The editor changes the equation, draws a new picture and saves.
    let updated_latex = "E = mc^2 + 1";
    let payload = editor_payload(&fetched["request"]["payload"], updated_latex, 2);
    let (status, png) = api_bytes(server.port, "POST", "/api/export/png", Some(&json!({"latex": updated_latex, "title": "Edited"})));
    assert_eq!(status, 200);
    assert_eq!(PreviewKind::sniff(&png), PreviewKind::Png);
    use base64::Engine as _;
    let encoded = base64::engine::general_purpose::STANDARD.encode(&png);
    let result = json!({
        "status": "saved",
        "equation": payload,
        "preview": { "kind": "png", "base64": encoded },
    });
    let (status, posted) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&result));
    assert_eq!(status, 200, "{posted}");
    assert_eq!(posted["status"], "saved");
    // The server renders the vector EMF picture from the edited payload; the
    // PNG from the editor is only a fallback carrier.
    assert_eq!(posted["preview_kind"], "emf");
    let stored_emf = std::fs::read(session_dir.join(RESULT_PREVIEW_FILE)).expect("stored picture");
    assert_eq!(posted["preview_bytes"], stored_emf.len());
    assert_eq!(PreviewKind::sniff(&stored_emf), PreviewKind::Emf);

    // The session process exits once the result document is in place.
    let (code, stdout, stderr) = session.wait(Duration::from_secs(20));
    assert_eq!(code, Some(0), "stdout: {stdout}\nstderr: {stderr}");
    let report: Value = serde_json::from_str(stdout.trim()).expect("session report json");
    assert_eq!(report["ok"], true);
    assert_eq!(report["status"], "saved");
    assert_eq!(report["session_id"], session_id.as_str());

    // The result document is what the OLE server reads.
    let outcome = read_result(&session_dir).expect("result.json written");
    let (payload, preview) = match outcome {
        EditOutcome::Updated { payload, preview, preview_wmf } => {
            assert!(preview_wmf.is_some(), "updated Windows metafile picture");
            (payload, preview.expect("updated picture"))
        }
        other => panic!("unexpected outcome {other:?}"),
    };
    assert_eq!(preview, stored_emf);
    let emf = formularly_picture::emf::EmfFile::parse(&preview).expect("vector EMF picture");
    emf.validate_handles().expect("EMF handle table");
    assert!(emf.formularly_comment().unwrap().is_some(), "payload travels in the EMF comment");
    let stored: Value = serde_json::from_slice(&std::fs::read(session_dir.join(RESULT_FILE)).unwrap()).unwrap();
    assert_eq!(stored["status"], "saved");
    assert_eq!(stored["previewFile"], RESULT_PREVIEW_FILE);
    assert_eq!(std::fs::read(session_dir.join(RESULT_PREVIEW_FILE)).unwrap(), stored_emf);
    // The classic WMF presentation is written beside the EMF one.
    assert_eq!(stored["previewWmfFile"], "result-preview.wmf");
    let stored_wmf = std::fs::read(session_dir.join("result-preview.wmf")).expect("stored WMF");
    assert_eq!(posted["preview_wmf_bytes"], stored_wmf.len());
    let wmf_file = formularly_picture::wmf::WmfFile::parse(&stored_wmf).expect("vector WMF picture");
    assert_eq!(payload["version"], 1);
    assert_eq!(payload["latex"], updated_latex);
    // The container sizes the object from the payload's render record and draws
    // the picture into that box, so the record must describe the drawn picture.
    // The editor sent the size of the old, shorter equation.
    let placeable = wmf_file.placeable.as_ref().expect("placeable header");
    let units = placeable.units_per_pt() as f64;
    let picture_width = (placeable.right - placeable.left) as f64 / units;
    let picture_height = (placeable.bottom - placeable.top) as f64 / units;
    let render_width = payload["render"]["width_pt"].as_f64().expect("render width");
    let render_height = payload["render"]["height_pt"].as_f64().expect("render height");
    assert!((render_width - picture_width).abs() < 0.1, "render width {render_width} vs picture {picture_width}");
    assert!((render_height - picture_height).abs() < 0.1, "render height {render_height} vs picture {picture_height}");
    assert_eq!(
        payload["render"]["height_twips"].as_i64(),
        Some((render_height * 20.0).round() as i64),
        "derived anchor values follow the new size"
    );
    let comment = wmf_file.formularly_comment().unwrap().expect("payload in the WMF comment");
    let carried: Value = serde_json::from_slice(&comment.payload).expect("payload json");
    assert_eq!(carried["render"]["height_pt"], payload["render"]["height_pt"], "the picture carries the final payload");

    // The OLE server applies the update: same identity, next revision, new
    // picture, and the object streams carry the new payload.
    let mut document = document;
    document.apply_update(payload, Some(preview.clone())).expect("apply update");
    assert_eq!(document.id(), original_id);
    assert_eq!(document.rev(), 2);
    assert_eq!(document.latex(), Some(updated_latex));
    assert_eq!(document.preview_kind(), Some(PreviewKind::Emf));
    let rebuilt = build_object_from_payload(&document.payload().clone(), document.preview(), 3, &BTreeMap::new(), 3)
        .expect("rebuild object");
    let parsed = parse_equation_object(&rebuilt, true).expect("reparsed object");
    assert_eq!(parsed.rev(), 2);
    assert_eq!(parsed.payload["latex"], updated_latex);
    assert_eq!(parsed.preview.as_deref(), Some(preview.as_slice()));
    assert_eq!(parsed.payload["render"]["preview"], "emf");
    assert_eq!(
        parsed.payload["render"]["preview_sha256"],
        formularly_ole::document::sha256_hex(&preview)
    );

    // Double-click again: the next session starts from revision 2 and shows
    // the edited equation; closing without changes leaves it as it is.
    let second_dir = dir.join("session-2");
    let second_request = EditRequest::from_document(&document, OpenMode::Panel);
    let second_eqe = prepare_session(&second_dir, &second_request).unwrap();
    let second = SessionProcess::start(&second_eqe, &second_dir, &state_dir, &["--timeout", "30"]);
    let pending = wait_for_pending(server.port, Duration::from_secs(15));
    let second_id = pending["session_id"].as_str().unwrap().to_string();
    assert_eq!(pending["mode"], "panel");
    assert_eq!(pending["rev"], 2);
    assert_eq!(pending["equation_id"], original_id.as_str());
    let claim = api(server.port, "POST", &format!("/api/ole/sessions/{second_id}/claim"), None, Some(&json!({"client_id": "panel-1"})));
    assert_eq!(claim.0, 200);
    let (status, fetched) = api(server.port, "GET", &format!("/api/ole/sessions/{second_id}"), None, None);
    assert_eq!(status, 200);
    assert_eq!(fetched["request"]["payload"]["latex"], updated_latex);
    assert_eq!(fetched["request"]["payload"]["rev"], 2);
    let (status, _) = api(server.port, "POST", &format!("/api/ole/sessions/{second_id}/result"), None, Some(&json!({"status": "unchanged"})));
    assert_eq!(status, 200);
    let (code, stdout, stderr) = second.wait(Duration::from_secs(20));
    assert_eq!(code, Some(0), "stdout: {stdout}\nstderr: {stderr}");
    assert_eq!(read_result(&second_dir), Some(EditOutcome::Unchanged));

    // Cancelling an edit returns the cancelled status and keeps the object.
    let third_dir = dir.join("session-3");
    let third_request = EditRequest::from_document(&document, OpenMode::Panel);
    let third_eqe = prepare_session(&third_dir, &third_request).unwrap();
    let third = SessionProcess::start(&third_eqe, &third_dir, &state_dir, &["--timeout", "30"]);
    let pending = wait_for_pending(server.port, Duration::from_secs(15));
    let third_id = pending["session_id"].as_str().unwrap().to_string();
    let (status, _) = api(server.port, "POST", &format!("/api/ole/sessions/{third_id}/result"), None, Some(&json!({"status": "cancelled"})));
    assert_eq!(status, 200);
    let (code, _, _) = third.wait(Duration::from_secs(20));
    assert_eq!(code, Some(0));
    assert_eq!(read_result(&third_dir), Some(EditOutcome::Cancelled));

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

/// When the OLE server lets go of the object (Word closed, the server ended)
/// it removes the session folder; the helper process must end then instead of
/// waiting for its time limit, and the session must leave the pending list.
#[test]
fn session_process_ends_when_its_session_folder_is_removed() {
    let dir = temp_dir("orphan");
    let docx = dir.join("doc.docx");
    let export = run(&["export", "--format", "docx", "--latex", "x^2", "--out", docx.to_str().unwrap()]);
    assert!(export.status.success());
    let (document, _) = document_from_export(&docx);
    let session_dir = dir.join("session");
    let request = EditRequest::from_document(&document, OpenMode::Window);
    let eqe = prepare_session(&session_dir, &request).unwrap();
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir);
    let session = SessionProcess::start(&eqe, &session_dir, &state_dir, &["--window", "--timeout", "120"]);
    let pending = wait_for_pending(server.port, Duration::from_secs(15));
    let session_id = pending["session_id"].as_str().unwrap().to_string();

    let started = Instant::now();
    std::fs::remove_dir_all(&session_dir).expect("remove the session folder");
    let (code, stdout, stderr) = session.wait(Duration::from_secs(15));
    assert!(started.elapsed() < Duration::from_secs(10), "helper took {:?}", started.elapsed());
    assert_ne!(code, Some(0), "stdout: {stdout}\nstderr: {stderr}");
    let report: Value = serde_json::from_str(stdout.trim()).expect("session report json");
    assert_eq!(report["ok"], false);
    assert!(report.to_string().contains("no longer connected"), "{report}");
    let (status, value) = api(server.port, "GET", "/api/ole/pending", None, None);
    assert_eq!(status, 200);
    let listed = value["sessions"].as_array().map(|list| list.iter().any(|item| item["session_id"] == session_id.as_str()));
    assert_eq!(listed, Some(false), "the session is withdrawn: {value}");

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

/// The service started for an editor window lives while the window's page
/// keeps asking (here every second) and stops by itself once it goes quiet.
#[test]
fn service_with_idle_limit_stays_while_asked_and_stops_when_quiet() {
    let dir = temp_dir("idle");
    let mut server = TestServer::start_with(&dir.join("state"), &["--exit-when-idle", "3"]);
    // Asked every second for six seconds: twice the idle limit, still running.
    for _ in 0..6 {
        std::thread::sleep(Duration::from_secs(1));
        let (status, _) = api(server.port, "GET", "/api/ole/pending", None, None);
        assert_eq!(status, 200);
    }
    assert!(matches!(server.child.try_wait(), Ok(None)), "service stopped while it was being asked");
    // Quiet from now on: it must end within a few seconds of the limit.
    let quiet = Instant::now();
    loop {
        if let Ok(Some(_)) = server.child.try_wait() {
            break;
        }
        assert!(quiet.elapsed() < Duration::from_secs(10), "service did not stop when idle");
        std::thread::sleep(Duration::from_millis(100));
    }
    assert!(quiet.elapsed() >= Duration::from_secs(2), "service stopped too early: {:?}", quiet.elapsed());
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn session_api_rejects_bad_requests() {
    let dir = temp_dir("reject");
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir);
    let docx = dir.join("doc.docx");
    let export = run(&["export", "--format", "docx", "--latex", "x^2", "--out", docx.to_str().unwrap()]);
    assert!(export.status.success());
    let (document, _) = document_from_export(&docx);
    let session_dir = dir.join("session");
    let request = EditRequest::from_document(&document, OpenMode::Panel);
    let eqe = prepare_session(&session_dir, &request).unwrap();

    let session_id = "0123456789abcdef0123456789abcdef";
    let body = json!({
        "session_id": session_id,
        "directory": session_dir.to_string_lossy(),
        "mode": "panel",
    });

    // Registration requires the bearer token and a real session directory.
    let (status, value) = api(server.port, "POST", "/api/ole/sessions", None, Some(&body));
    assert_eq!(status, 401);
    assert_eq!(value["code"], "authentication_failed");
    let (status, value) = api(
        server.port,
        "POST",
        "/api/ole/sessions",
        Some("wrong-token"),
        Some(&body),
    );
    assert_eq!(status, 401);
    assert_eq!(value["code"], "authentication_failed");

    let empty = dir.join("empty");
    std::fs::create_dir_all(&empty).unwrap();
    let missing = json!({"session_id": session_id, "directory": empty.to_string_lossy()});
    let (status, value) = api(server.port, "POST", "/api/ole/sessions", Some(&server.token), Some(&missing));
    assert_eq!(status, 400);
    assert_eq!(value["code"], "missing_request");
    let bad_id = json!({"session_id": "abc", "directory": session_dir.to_string_lossy()});
    let (status, value) = api(server.port, "POST", "/api/ole/sessions", Some(&server.token), Some(&bad_id));
    assert_eq!(status, 400);
    assert_eq!(value["code"], "invalid_session_id");

    let (status, value) = api(server.port, "POST", "/api/ole/sessions", Some(&server.token), Some(&body));
    assert_eq!(status, 200, "{value}");
    assert_eq!(value["mode"], "panel");
    assert!(value["window_url"].as_str().unwrap().contains("?olesession="));

    // Unknown sessions and malformed identifiers.
    let (status, value) = api(server.port, "GET", "/api/ole/sessions/ffffffffffffffffffffffffffffffff", None, None);
    assert_eq!(status, 404);
    assert_eq!(value["code"], "unknown_session");
    let (status, _) = api(server.port, "GET", "/api/ole/sessions/not-a-session", None, None);
    assert_eq!(status, 400);

    // An invalid equation and an unknown status are refused and leave no result.
    let invalid = json!({"status": "saved", "equation": {"format": "something-else", "id": "eq_X", "version": 1}});
    let (status, value) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&invalid));
    assert_eq!(status, 422);
    assert_eq!(value["code"], "invalid_equation");
    let missing_equation = json!({"status": "saved"});
    let (status, value) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&missing_equation));
    assert_eq!(status, 422);
    assert_eq!(value["code"], "missing_equation");
    let wrong_status = json!({"status": "approved"});
    let (status, value) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&wrong_status));
    assert_eq!(status, 422);
    assert_eq!(value["code"], "unknown_status");
    let wrong_preview = json!({
        "status": "saved",
        "equation": request_payload(&request),
        "preview": {"base64": "bm90IGEgcGljdHVyZQ=="}
    });
    let (status, value) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&wrong_preview));
    assert_eq!(status, 422);
    assert_eq!(value["code"], "invalid_preview");
    assert!(!session_dir.join(RESULT_FILE).exists(), "failed requests must not write a result");

    // A valid result is accepted once; the session is then closed.
    let good = json!({"status": "saved", "equation": request_payload(&request)});
    let (status, value) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&good));
    assert_eq!(status, 200, "{value}");
    assert_eq!(value["preview_kind"], "emf");
    assert!(value["preview_bytes"].as_u64().unwrap() > 0, "{value}");
    let (status, value) = api(server.port, "POST", &format!("/api/ole/sessions/{session_id}/result"), None, Some(&good));
    assert_eq!(status, 404);
    assert_eq!(value["code"], "unknown_session");
    let outcome = read_result(&session_dir).expect("result written");
    match outcome {
        EditOutcome::Updated { payload, preview, preview_wmf } => {
            assert_eq!(payload["version"], 1);
            let picture = preview.expect("vector picture rendered from the payload");
            assert_eq!(PreviewKind::sniff(&picture), PreviewKind::Emf);
            formularly_picture::emf::EmfFile::parse(&picture).expect("vector EMF picture");
            let wmf = preview_wmf.expect("Windows metafile rendering");
            formularly_picture::wmf::WmfFile::parse(&wmf).expect("vector WMF picture");
        }
        other => panic!("unexpected outcome {other:?}"),
    }

    // The session process reports a usage error when the session has no request.
    let output = run(&[
        "--open-object",
        eqe.to_str().unwrap(),
        "--ole-session",
        empty.to_str().unwrap(),
        "--state-dir",
        state_dir.to_str().unwrap(),
        "--no-browser",
    ]);
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("cannot read"));
    // Without a running service the session refuses to wait when asked to.
    let nostart_dir = dir.join("session-nostart");
    prepare_session(&nostart_dir, &request).unwrap();
    let output = run(&[
        "--open-object",
        nostart_dir.join(EQUATION_FILE).to_str().unwrap(),
        "--ole-session",
        nostart_dir.to_str().unwrap(),
        "--state-dir",
        dir.join("no-state").to_str().unwrap(),
        "--no-browser",
        "--no-start",
    ]);
    assert_eq!(output.status.code(), Some(3));
    assert_eq!(read_result(&nostart_dir), Some(EditOutcome::Failed("Formularly is not running".to_string())));

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

fn request_payload(request: &EditRequest) -> Value {
    serde_json::from_str(&request.payload_json).expect("payload json")
}

fn api_text(
    port: u16,
    method: &str,
    target: &str,
    bearer: Option<&str>,
    body: Option<&Value>,
) -> (u16, String) {
    let payload = body.map(|value| serde_json::to_vec(value).unwrap()).unwrap_or_default();
    let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect");
    stream.set_read_timeout(Some(Duration::from_secs(30))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(30))).unwrap();
    let mut head = format!("{method} {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\nAccept: text/plain\r\n");
    if let Some(token) = bearer {
        head.push_str(&format!("Authorization: Bearer {token}\r\n"));
    }
    if body.is_some() {
        head.push_str("Content-Type: application/json; charset=utf-8\r\n");
        head.push_str(&format!("Content-Length: {}\r\n", payload.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes()).unwrap();
    if !payload.is_empty() {
        stream.write_all(&payload).unwrap();
    }
    stream.flush().unwrap();
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes).unwrap();
    let end = bytes
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap_or_else(|| panic!("incomplete response: {:?}", String::from_utf8_lossy(&bytes[..bytes.len().min(200)])));
    let head_text = String::from_utf8_lossy(&bytes[..end]).to_string();
    let status: u16 = head_text
        .split_whitespace()
        .nth(1)
        .and_then(|value| value.parse().ok())
        .expect("status line");
    (status, String::from_utf8_lossy(&bytes[end + 4..]).to_string())
}

fn manifest_get(text: &str, key: &str) -> Option<String> {
    let prefix = format!("{key}=");
    text.lines().find_map(|line| line.strip_prefix(&prefix).map(str::to_string))
}

#[test]
fn automation_endpoints_render_resolve_and_stage() {
    let dir = temp_dir("automation");
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir);

    let (status, health) = api_text(server.port, "GET", "/api/automation/health", None, None);
    assert_eq!(status, 200);
    assert!(health.starts_with("formularly-word/1\n"), "{health}");
    assert!(health.contains("ok=1\n"), "{health}");
    assert!(health.contains("service=formularly-word-automation\n"), "{health}");

    let ast = json!({"version": 1, "type": "math", "children": [{"type": "char", "value": "x", "role": "variable"}]});
    let payload = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": "eq_0123456789AB",
        "rev": 2,
        "kind": "display",
        "source": "word",
        "ast": ast,
        "latex": "x",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-02T00:00:00Z"
    });
    let body = json!({
        "protocol": "formularly-word/1",
        "action": "insert-display",
        "payload": payload,
        "options": {"host": "word", "numbered": false},
        "include_flatopc": false
    });
    let (status, text) = api_text(server.port, "POST", "/api/automation/prepare", None, Some(&body));
    assert_eq!(status, 200, "{text}");
    assert!(text.starts_with("formularly-word/1\n"), "{text}");
    assert!(text.contains("ok=1\n"), "{text}");
    assert_eq!(manifest_get(&text, "id").as_deref(), Some("eq_0123456789AB"));
    assert_eq!(manifest_get(&text, "rev").as_deref(), Some("2"));
    assert_eq!(manifest_get(&text, "display").as_deref(), Some("1"));
    assert_eq!(manifest_get(&text, "numbered").as_deref(), Some("0"));
    assert!(manifest_get(&text, "alt_text").unwrap().contains("[eqe:v1:eq_0123456789AB#r2]"));
    assert!(manifest_get(&text, "width_pt").and_then(|v| v.parse::<f64>().ok()).unwrap() > 0.0);

    let png_path = manifest_get(&text, "png").expect("png path");
    let svg_path = manifest_get(&text, "svg").expect("svg path");
    let meta_path = manifest_get(&text, "meta_xml").expect("meta path");
    let payload_path = manifest_get(&text, "payload_json").expect("payload path");
    let png = std::fs::read(&png_path).expect("png file");
    let stored = formularly_ooxml::clipboard::extract_png_payload(&png, None).expect("png payload");
    let stored_value: Value = serde_json::from_slice(&stored).unwrap();
    assert_eq!(stored_value["id"], "eq_0123456789AB");
    assert_eq!(stored_value["rev"], 2);
    let svg = std::fs::read(&svg_path).expect("svg file");
    let stored_svg = formularly_ooxml::clipboard::extract_svg_payload(&svg, "metadata").expect("svg payload");
    assert!(String::from_utf8_lossy(&stored_svg).contains("eq_0123456789AB"));
    let meta = std::fs::read_to_string(&meta_path).expect("meta file");
    assert!(meta.contains("<eqe:payload"), "{meta}");
    let stored_payload: Value = serde_json::from_str(&std::fs::read_to_string(&payload_path).unwrap()).unwrap();
    assert_eq!(stored_payload["id"], "eq_0123456789AB");
    assert_eq!(stored_payload["rev"], 2);

    let alt = manifest_get(&text, "alt_text").unwrap();
    // A picture alone is enough when WordOpenXML carries the media part.
    let flat = format!(
        "<?xml version=\"1.0\"?><pkg:package xmlns:pkg=\"http://schemas.microsoft.com/office/2006/xmlPackage\"><pkg:part pkg:name=\"/word/media/image1.png\"><pkg:binaryData>{}</pkg:binaryData></pkg:part></pkg:package>",
        {
            use base64::Engine as _;
            base64::engine::general_purpose::STANDARD.encode(&png)
        }
    );
    let flat_path = dir.join("word-openxml.xml");
    std::fs::write(&flat_path, flat).unwrap();
    let picture_only = json!({
        "protocol": "formularly-word/1",
        "action": "resolve-selection",
        "alt_text": alt,
        "word_openxml_path": flat_path.to_string_lossy(),
        "eq_id": "eq_0123456789AB"
    });
    let (status, from_picture) = api_text(server.port, "POST", "/api/automation/resolve-selection", None, Some(&picture_only));
    assert_eq!(status, 200, "{from_picture}");
    assert!(from_picture.contains("ok=1\n"), "{from_picture}");
    assert_eq!(manifest_get(&from_picture, "id").as_deref(), Some("eq_0123456789AB"));

    let resolve_body = json!({
        "protocol": "formularly-word/1",
        "action": "resolve-selection",
        "alt_text": alt,
        "custom_xml_path": meta_path,
        "eq_id": "eq_0123456789AB"
    });
    let (status, resolved) = api_text(server.port, "POST", "/api/automation/resolve-selection", None, Some(&resolve_body));
    assert_eq!(status, 200, "{resolved}");
    assert!(resolved.contains("ok=1\n"), "{resolved}");
    assert_eq!(manifest_get(&resolved, "id").as_deref(), Some("eq_0123456789AB"));
    assert_eq!(manifest_get(&resolved, "display").as_deref(), Some("1"));
    let resolved_payload_path = manifest_get(&resolved, "payload_json").unwrap();
    let resolved_payload: Value = serde_json::from_str(&std::fs::read_to_string(&resolved_payload_path).unwrap()).unwrap();
    assert_eq!(resolved_payload["id"], "eq_0123456789AB");
    assert_eq!(resolved_payload["latex"], "x");

    let stage_body = json!({
        "protocol": "formularly-word/1",
        "action": "stage",
        "host": "word",
        "slot": "default",
        "payload": stored_payload
    });
    let (status, staged) = api_text(server.port, "POST", "/api/automation/stage", None, Some(&stage_body));
    assert_eq!(status, 200, "{staged}");
    assert!(staged.contains("ok=1\n"), "{staged}");
    assert_eq!(manifest_get(&staged, "id").as_deref(), Some("eq_0123456789AB"));
    let take_body = json!({"protocol": "formularly-word/1", "action": "take", "host": "word", "slot": "default"});
    let (status, taken) = api_text(server.port, "POST", "/api/automation/take", None, Some(&take_body));
    assert_eq!(status, 200, "{taken}");
    assert!(taken.contains("ok=1\n"), "{taken}");
    assert_eq!(manifest_get(&taken, "action").as_deref(), Some("take"));
    assert_eq!(manifest_get(&taken, "id").as_deref(), Some("eq_0123456789AB"));
    assert!(std::path::Path::new(&manifest_get(&taken, "payload_json").unwrap()).is_file());
    let (status, missing) = api_text(server.port, "POST", "/api/automation/take", None, Some(&take_body));
    assert_eq!(status, 200);
    assert!(missing.contains("ok=0\n"), "{missing}");
    assert!(missing.contains("error="), "{missing}");

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn inline_session_manifest_returns_editor_result_payload() {
    let dir = temp_dir("manifest-session");
    let state_dir = dir.join("state");
    let server = TestServer::start(&state_dir);
    let body = json!({
        "latex": "x^2",
        "equationId": "eq_0123456789AB",
        "mode": "panel",
        "host": "word",
        "inline": false,
        "response_format": "manifest"
    });
    let (status, text) = api_text(
        server.port,
        "POST",
        "/api/ole/sessions?format=manifest",
        Some(&server.token),
        Some(&body),
    );
    assert_eq!(status, 200, "{text}");
    assert!(text.starts_with("formularly-word/1\n"), "{text}");
    assert!(text.contains("ok=1\n"), "{text}");
    let session_id = manifest_get(&text, "session_id").expect("session id");
    assert_eq!(session_id.len(), 32);
    assert!(manifest_get(&text, "window_url").unwrap().contains("?olesession="));

    let (status, pending) = api_text(
        server.port,
        "GET",
        &format!("/api/ole/sessions/{session_id}/result?format=manifest"),
        None,
        None,
    );
    assert_eq!(status, 200, "{pending}");
    assert!(pending.contains("ready=0\n"), "{pending}");
    assert!(pending.contains("status=pending\n"), "{pending}");

    let (status, fetched) = api(server.port, "GET", &format!("/api/ole/sessions/{session_id}"), None, None);
    assert_eq!(status, 200, "{fetched}");
    let equation = fetched["request"]["payload"].clone();
    assert!(equation.is_object(), "{fetched}");
    let result = json!({"status": "saved", "equation": equation});
    let (status, posted) = api(
        server.port,
        "POST",
        &format!("/api/ole/sessions/{session_id}/result"),
        None,
        Some(&result),
    );
    assert_eq!(status, 200, "{posted}");
    assert_eq!(posted["status"], "saved");

    let (status, saved) = api_text(
        server.port,
        "GET",
        &format!("/api/ole/sessions/{session_id}/result?format=manifest"),
        None,
        None,
    );
    assert_eq!(status, 200, "{saved}");
    assert!(saved.contains("ready=1\n"), "{saved}");
    assert!(saved.contains("status=saved\n"), "{saved}");
    let payload_path = manifest_get(&saved, "payload_json").expect("payload file");
    let stored: Value = serde_json::from_str(&std::fs::read_to_string(&payload_path).unwrap()).unwrap();
    assert_eq!(stored["id"], equation["id"]);

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}
