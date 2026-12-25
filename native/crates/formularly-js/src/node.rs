//! Node.js host for the bundled maths engine.
//!
//! The host spawns one `node` process running `node/runner.mjs`, which loads
//! the same `engine_bundle.js` as the QuickJS runtime and answers
//! line-delimited JSON requests. It is used for parity checks between the two
//! hosts and as a development fallback when the embedded runtime cannot be
//! built.

use crate::{sha256_hex, EngineBackend, EngineError, EngineExt, EngineResult};
use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::Mutex;

const RUNNER: &str = include_str!("../node/runner.mjs");

struct NodeProc {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
    next_id: u64,
}

impl Drop for NodeProc {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// A [`formularly_core::engine::MathEngine`] backed by a Node.js child process.
pub struct NodeEngine {
    proc: Mutex<NodeProc>,
    node: PathBuf,
}

/// Find a Node.js executable: `FORMULARLY_NODE`, then `node` on `PATH`,
/// then the per-user install locations.
pub fn locate_node() -> Option<PathBuf> {
    if let Some(path) = std::env::var_os("FORMULARLY_NODE") {
        let candidate = PathBuf::from(path);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    if let Some(paths) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&paths) {
            for name in ["node", "node.exe"] {
                let candidate = dir.join(name);
                if candidate.is_file() {
                    return Some(candidate);
                }
            }
        }
    }
    for key in ["HOME", "USERPROFILE"] {
        if let Some(home) = std::env::var_os(key) {
            for relative in [".local/node/bin/node", ".local/node/bin/node.exe", "node/node.exe"] {
                let candidate = PathBuf::from(&home).join(relative);
                if candidate.is_file() {
                    return Some(candidate);
                }
            }
        }
    }
    None
}

/// Path of the `engine_bundle.js` file used by the Node host.
pub fn engine_bundle_path() -> PathBuf {
    if let Some(path) = std::env::var_os("FORMULARLY_ENGINE_BUNDLE") {
        return PathBuf::from(path);
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("src/engine_bundle.js")
}

impl NodeEngine {
    /// Start a Node process running the bundle and verify the version.
    pub fn new() -> EngineResult<Self> {
        let node = locate_node().ok_or_else(|| {
            EngineError::new(
                "node-missing",
                "Node.js was not found (set FORMULARLY_NODE or put node on PATH) for the Node engine backend",
            )
        })?;
        let bundle_path = engine_bundle_path();
        let bytes = std::fs::read(&bundle_path).map_err(|err| {
            EngineError::new(
                "bundle-missing",
                format!("cannot read engine bundle {}: {err}", bundle_path.display()),
            )
        })?;
        let hash = sha256_hex(&bytes);
        if hash != crate::bundle_sha256() {
            return Err(EngineError::new(
                "bundle-mismatch",
                format!(
                    "engine bundle {} has hash {hash}, embedded bundle has {}",
                    bundle_path.display(),
                    crate::bundle_sha256()
                ),
            ));
        }
        let mut child = Command::new(&node)
            .arg("--input-type=module")
            .arg("-e")
            .arg(RUNNER)
            .env("FORMULARLY_ENGINE_BUNDLE", &bundle_path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .map_err(|err| EngineError::new("node-spawn", format!("cannot start {}: {err}", node.display())))?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| EngineError::new("node-spawn", "node stdin is not available"))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| EngineError::new("node-spawn", "node stdout is not available"))?;
        let engine = Self {
            proc: Mutex::new(NodeProc { child, stdin, stdout: BufReader::new(stdout), next_id: 1 }),
            node,
        };
        let health = <Self as EngineExt>::health(&engine)?;
        if !health.version_match {
            return Err(EngineError::new(
                "version-mismatch",
                format!(
                    "engine bundle version {} does not match product version {}",
                    health.engine_version, health.product_version
                ),
            ));
        }
        Ok(engine)
    }

    /// Node.js executable backing this engine.
    pub fn node_path(&self) -> &PathBuf {
        &self.node
    }
}

impl EngineBackend for NodeEngine {
    fn invoke_backend(&self, method: &str, args: Vec<String>) -> EngineResult<Value> {
        let mut guard = self
            .proc
            .lock()
            .map_err(|_| EngineError::transport("node engine lock is poisoned"))?;
        let proc = &mut *guard;
        let id = proc.next_id;
        proc.next_id += 1;
        let request = serde_json::json!({ "id": id, "method": method, "args": args });
        let line = serde_json::to_string(&request)?;
        proc.stdin
            .write_all(line.as_bytes())
            .and_then(|_| proc.stdin.write_all(b"\n"))
            .and_then(|_| proc.stdin.flush())
            .map_err(|err| EngineError::transport(format!("node write failed: {err}")))?;
        let mut response = String::new();
        loop {
            response.clear();
            let read = proc
                .stdout
                .read_line(&mut response)
                .map_err(|err| EngineError::transport(format!("node read failed: {err}")))?;
            if read == 0 {
                return Err(EngineError::transport("node engine exited before replying"));
            }
            if !response.trim().is_empty() {
                break;
            }
        }
        let value: Value = serde_json::from_str(response.trim())
            .map_err(|err| EngineError::new("protocol", format!("node returned invalid JSON: {err}")))?;
        if value.get("id").and_then(Value::as_u64) != Some(id) {
            let is_null_id = value.get("id").map(|id| id.is_null()).unwrap_or(false);
            if is_null_id && value.get("ok").and_then(Value::as_bool) == Some(false) {
                return Err(crate::error_from_value(value.get("error")));
            }
            return Err(EngineError::new(
                "protocol",
                format!(
                    "node response id mismatch: expected {id}, got {}",
                    value.get("id").cloned().unwrap_or(Value::Null)
                ),
            ));
        }
        if value.get("ok").and_then(Value::as_bool) == Some(true) {
            Ok(value.get("value").cloned().unwrap_or(Value::Null))
        } else {
            Err(crate::error_from_value(value.get("error")))
        }
    }

    fn runtime_name(&self) -> &'static str {
        "node"
    }

    fn bundle_sha256_hex(&self) -> &'static str {
        crate::bundle_sha256()
    }

    fn bundle_len(&self) -> usize {
        crate::bundle_bytes()
    }
}
