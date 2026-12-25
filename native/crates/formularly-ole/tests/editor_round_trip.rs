//! End-to-end check of the editing hand-off: an equation object is decoded
//! from its streams, opened through a session directory, edited by a
//! simulated editor and written back with a new revision and picture.

use formularly_ole::document::EquationDocument;
use formularly_ole::protocol::{OpenMode, PreviewKind, EQUATION_STREAM, PROGID};
use formularly_ole::session::{
    cleanup_session, new_session_dir_in, prepare_session, read_result, write_result, EditOutcome,
    EditRequest, EditorHost, EQUATION_FILE, PREVIEW_FILE, REQUEST_FILE,
};
use formularly_ole::streams::{read_object, write_object, StreamSet};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

static NEXT_ROOT: AtomicU64 = AtomicU64::new(0);

/// Private session root for one test, removed by the caller.
fn session_root(name: &str) -> PathBuf {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let id = NEXT_ROOT.fetch_add(1, Ordering::SeqCst);
    let root = std::env::temp_dir().join(format!(
        "formularly-ole-roundtrip-{name}-{}-{nanos}-{id}",
        std::process::id()
    ));
    let _ = fs::remove_dir_all(&root);
    fs::create_dir_all(&root).unwrap();
    root
}

/// A stand-in editor that behaves like the application: it reads the request,
/// modifies the LaTeX source, replaces the preview picture and writes the
/// result document.
struct ScriptedEditor {
    seen: Mutex<Vec<String>>,
    picture: Vec<u8>,
    root: PathBuf,
}

impl EditorHost for ScriptedEditor {
    fn open(
        &self,
        request: &EditRequest,
        pump: &mut dyn FnMut(),
    ) -> EditOutcome {
        pump();
        self.seen.lock().unwrap().push(request.equation_id.clone());
        let dir = new_session_dir_in(&self.root).expect("session directory");
        let eqe = prepare_session(&dir, request).expect("session files");
        let eqe_json: Value =
            serde_json::from_slice(&fs::read(&eqe).expect("eqe file")).expect("eqe json");
        assert_eq!(eqe_json["format"], "equation-editor");
        let request_json: Value = serde_json::from_slice(
            &fs::read(dir.join(REQUEST_FILE)).expect("request file"),
        )
        .expect("request json");
        assert_eq!(request_json["mode"], "window");
        let mut payload: Value = request_json["payload"].clone();
        payload["latex"] = json!("E = mc^2 + 1");
        payload["ast"]["children"] = json!([{"type": "text", "value": "edited"}]);
        let outcome = EditOutcome::Updated {
            payload,
            preview: Some(self.picture.clone()),
            preview_wmf: None,
        };
        write_result(&dir, &outcome).expect("result file");
        let read_back = read_result(&dir).expect("result readable");
        assert_eq!(read_back, outcome);
        cleanup_session(&dir);
        outcome
    }
}

fn initial_document() -> EquationDocument {
    let payload = json!({
        "format": "formularly-equation",
        "format_version": 1,
        "id": "eq_ROUNDTRIP01",
        "rev": 1,
        "kind": "inline",
        "ast": {"version": 1, "type": "math", "style": "inline", "children": []},
        "latex": "E = mc^2",
        "source": "word",
        "render": {"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0},
    });
    let preview = vec![0xD7, 0xCD, 0xC6, 0x9A, 1, 2, 3, 4];
    EquationDocument::from_parts(payload, Some(preview), false).unwrap()
}

#[test]
fn editing_session_updates_revision_picture_and_streams() {
    let document = initial_document();
    let mut set: StreamSet = write_object(&document);
    // The object round-trips through the stream snapshot before editing.
    let object = read_object(&set, true).unwrap();
    assert_eq!(object.progid(), PROGID);
    assert_eq!(object.document.rev(), 1);

    let root = session_root("editing");
    let editor = Arc::new(ScriptedEditor {
        seen: Mutex::new(Vec::new()),
        root: root.clone(),
        picture: {
            let mut png = b"\x89PNG\r\n\x1a\n".to_vec();
            png.extend_from_slice(b"updated-picture");
            png
        },
    });
    let request = EditRequest::from_document(&object.document, OpenMode::Window);
    let mut pump_calls = 0;
    let outcome = editor.open(&request, &mut || pump_calls += 1);
    assert!(pump_calls >= 1);
    assert_eq!(editor.seen.lock().unwrap().as_slice(), ["eq_ROUNDTRIP01"]);

    let (payload, preview) = match outcome {
        EditOutcome::Updated { payload, preview, .. } => (payload, preview),
        other => panic!("unexpected outcome {other:?}"),
    };
    let mut document = object.document;
    document.apply_update(payload, preview).unwrap();
    assert_eq!(document.id(), "eq_ROUNDTRIP01");
    assert_eq!(document.rev(), 2);
    assert_eq!(document.kind(), "inline");
    assert_eq!(document.latex(), Some("E = mc^2 + 1"));
    assert_eq!(document.preview_kind(), Some(PreviewKind::Png));
    let digest = formularly_ole::document::sha256_hex(document.preview().unwrap());
    assert_eq!(
        document.render().unwrap()["preview_sha256"],
        Value::String(digest)
    );
    // The new picture is written to the preview stream and verifies.
    set = write_object(&document);
    let reparsed = read_object(&set, true).unwrap();
    assert_eq!(reparsed.document.rev(), 2);
    assert_eq!(reparsed.document.latex(), Some("E = mc^2 + 1"));
    assert_eq!(reparsed.document.preview(), document.preview());
    // Stream names stay the same.
    assert!(set.contains(EQUATION_STREAM));
    assert!(set.contains(formularly_ole::protocol::PREVIEW_STREAM));
    assert_eq!(set.get(EQUATION_STREAM).unwrap().len(), document.canonical_bytes().len());
    cleanup_session(&root);
}

#[test]
fn session_files_exist_while_the_editor_works() {
    let document = initial_document();
    let request = EditRequest::from_document(&document, OpenMode::Panel);
    let root = session_root("files");
    let dir = new_session_dir_in(&root).unwrap();
    assert!(Path::new(&dir).starts_with(&root));
    let eqe = prepare_session(&dir, &request).unwrap();
    assert_eq!(eqe.file_name().unwrap().to_string_lossy(), EQUATION_FILE);
    assert!(dir.join(REQUEST_FILE).is_file());
    assert!(dir.join(PREVIEW_FILE).is_file());
    assert_eq!(
        fs::read(dir.join(PREVIEW_FILE)).unwrap(),
        document.preview().unwrap()
    );
    // No result yet: the host keeps waiting.
    assert_eq!(read_result(&dir), None);
    cleanup_session(&dir);
    cleanup_session(&root);
}

#[test]
fn cancelled_session_leaves_the_document_alone() {
    let document = initial_document();
    let request = EditRequest::from_document(&document, OpenMode::Panel);
    let root = session_root("cancelled");
    let dir = new_session_dir_in(&root).unwrap();
    assert!(dir.starts_with(&root));
    prepare_session(&dir, &request).unwrap();
    write_result(&dir, &EditOutcome::Cancelled).unwrap();
    assert_eq!(read_result(&dir), Some(EditOutcome::Cancelled));
    let mut copy = document.clone();
    // Nothing to apply: the caller keeps the original document and revision.
    assert_eq!(copy.rev(), 1);
    copy.set_preview(None);
    assert_eq!(copy.rev(), 1);
    cleanup_session(&dir);
    cleanup_session(&root);
}
