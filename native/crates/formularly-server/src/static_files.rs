//! Static files for the web app, the Office add-ins and bundled data.
//!
//! One set of rules serves the web app for every server:
//!
//! * `/office/...` maps to `office/...` in the resource root.
//! * `/app/...` maps to `app/...`.
//! * `/data/...` maps to `app/data/...`, the data files the editor and the
//!   Office add-ins load with `./data/...`; a path that does not exist there
//!   is looked up in the bundled top-level `data/` directory.
//! * `/...` maps to `app/...` as well, so `/index.html`, `/js/...` and
//!   `/styles/...` work as they did when the app directory was the document
//!   root.
//! * `/presets/<name>` reads `data/presets/<name>.eqp`.
//!
//! Static files are revalidated on every use (`Cache-Control: no-cache`) with
//! a strong ETag derived from modification time and size, and a
//! `Last-Modified` date; `If-None-Match` and `If-Modified-Since` produce
//! `304 Not Modified`. A single `Range: bytes=...` request answers `206
//! Partial Content` (or `416 Range Not Satisfiable` when the range lies
//! outside the file); byte ranges are advertised with `Accept-Ranges: bytes`.
//! Paths that escape their root through `..`, backslashes or symbolic links
//! are refused.

use crate::http::{Request, Response};
use crate::util::{http_date, parse_http_date, percent_decode, sha256_hex};
use std::path::{Component, Path, PathBuf};
use std::time::UNIX_EPOCH;

/// Service-worker cache name for the running product version.
pub fn service_worker_cache_name() -> String {
    format!("formularly-v{}", formularly_core::PRODUCT_VERSION)
}

/// Rewrite the `CACHE` constant of a service worker so the cache name always
/// carries the running product version, even if the source file lags behind.
pub fn patch_service_worker(source: &str) -> String {
    let target = service_worker_cache_name();
    let mut out = String::with_capacity(source.len() + 8);
    let mut patched = false;
    for line in source.split_inclusive('\n') {
        if !patched && line.trim_start().starts_with("const CACHE") {
            let indent: String = line.chars().take_while(|c| *c == ' ' || *c == '\t').collect();
            let newline = if line.ends_with('\n') { "\n" } else { "" };
            out.push_str(&format!("{indent}const CACHE = '{target}';{newline}"));
            patched = true;
        } else {
            out.push_str(line);
        }
    }
    if !patched {
        out.insert_str(0, &format!("const CACHE = '{target}';\n"));
    }
    out
}

/// Content type for a file name.
pub fn mime_for(path: &Path) -> &'static str {
    let ext = path
        .extension()
        .map(|e| e.to_string_lossy().to_ascii_lowercase())
        .unwrap_or_default();
    match ext.as_str() {
        "html" | "htm" => "text/html; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "json" => "application/json; charset=utf-8",
        "webmanifest" => "application/manifest+json; charset=utf-8",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "gif" => "image/gif",
        "webp" => "image/webp",
        "ico" => "image/x-icon",
        "woff" => "font/woff",
        "woff2" => "font/woff2",
        "ttf" => "font/ttf",
        "otf" => "font/otf",
        "wasm" => "application/wasm",
        "txt" | "eqp" | "tex" | "latex" => "text/plain; charset=utf-8",
        "xml" | "mml" => "application/xml; charset=utf-8",
        "csv" => "text/csv; charset=utf-8",
        "map" => "application/json; charset=utf-8",
        "md" => "text/markdown; charset=utf-8",
        "pdf" => "application/pdf",
        "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pptx" => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "xlsx" => "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "mp3" => "audio/mpeg",
        "wav" => "audio/wav",
        "webm" => "video/webm",
        _ => "application/octet-stream",
    }
}

/// Outcome of evaluating a `Range` request header against a file length.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum RangeOutcome {
    /// No usable single byte range: send the whole file.
    Full,
    /// Inclusive byte range `(start, end)`.
    Partial(u64, u64),
    /// A valid `bytes=` range that lies outside the file.
    Unsatisfiable,
}

/// Parse a single `Range: bytes=...` header for a representation of `len`
/// bytes. Multiple ranges and malformed values are ignored (the full file is
/// sent), matching what the HTTP specification allows.
fn parse_range(header: &str, len: u64) -> RangeOutcome {
    let value = header.trim();
    let Some(spec) = value.strip_prefix("bytes=") else {
        return RangeOutcome::Full;
    };
    if spec.contains(',') {
        return RangeOutcome::Full;
    }
    let spec = spec.trim();
    let Some((start_text, end_text)) = spec.split_once('-') else {
        return RangeOutcome::Full;
    };
    let start_text = start_text.trim();
    let end_text = end_text.trim();
    if start_text.is_empty() {
        let Ok(suffix) = end_text.parse::<u64>() else {
            return RangeOutcome::Full;
        };
        if suffix == 0 || len == 0 {
            return RangeOutcome::Unsatisfiable;
        }
        let start = len.saturating_sub(suffix);
        return RangeOutcome::Partial(start, len - 1);
    }
    let Ok(start) = start_text.parse::<u64>() else {
        return RangeOutcome::Full;
    };
    let end = if end_text.is_empty() {
        len.saturating_sub(1)
    } else {
        match end_text.parse::<u64>() {
            Ok(end) if end >= start => end.min(len.saturating_sub(1)),
            _ => return RangeOutcome::Full,
        }
    };
    if len == 0 || start >= len {
        return RangeOutcome::Unsatisfiable;
    }
    RangeOutcome::Partial(start, end)
}

/// The directories served as static content.
#[derive(Debug, Clone)]
pub struct StaticSite {
    pub app_dir: PathBuf,
    pub office_dir: PathBuf,
    pub data_dir: PathBuf,
}

impl StaticSite {
    /// Build from the resource root that contains `app/`, `office/` and `data/`.
    pub fn new(root: &Path) -> Self {
        Self {
            app_dir: root.join("app"),
            office_dir: root.join("office"),
            data_dir: root.join("data"),
        }
    }

    /// Preset names (without extension) from `data/presets/*.eqp`.
    pub fn list_presets(&self) -> Vec<String> {
        let dir = self.data_dir.join("presets");
        let mut names = Vec::new();
        if let Ok(entries) = std::fs::read_dir(&dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_file() && path.extension().map(|e| e == "eqp").unwrap_or(false) {
                    if let Some(stem) = path.file_stem() {
                        names.push(stem.to_string_lossy().into_owned());
                    }
                }
            }
        }
        names.sort();
        names
    }

    /// Read one preset by name (`.eqp` optional). Rejects separators and
    /// parent-directory segments.
    pub fn read_preset(&self, raw_name: &str) -> Result<Vec<u8>, (u16, String)> {
        let name = raw_name.trim();
        if name.is_empty()
            || name.contains('/')
            || name.contains('\\')
            || name.contains("..")
            || name.contains('\0')
        {
            return Err((400, "Invalid preset name".into()));
        }
        let dir = self.data_dir.join("presets");
        let mut file = dir.join(name);
        if !file.exists() && !name.ends_with(".eqp") {
            file = dir.join(format!("{name}.eqp"));
        }
        let resolved = match file.canonicalize() {
            Ok(path) => path,
            Err(_) => return Err((404, "Preset not found".into())),
        };
        let base = dir.canonicalize().unwrap_or(dir);
        if !resolved.starts_with(&base) || !resolved.is_file() {
            return Err((404, "Preset not found".into()));
        }
        std::fs::read(&resolved).map_err(|err| (500, format!("Could not read preset: {err}")))
    }

    /// Resolve a file below `base`, refusing anything that escapes it.
    fn resolve_in(base: &Path, relative: &Path) -> Option<(PathBuf, PathBuf)> {
        let base_canonical = base.canonicalize().ok()?;
        let mut target = base_canonical.join(relative);
        if target.is_dir() {
            target = target.join("index.html");
        }
        let resolved = target.canonicalize().ok()?;
        if !resolved.starts_with(&base_canonical) || !resolved.is_file() {
            return None;
        }
        Some((base_canonical, resolved))
    }

    fn resolve_target(&self, decoded_path: &str) -> Option<(PathBuf, PathBuf)> {
        let trimmed = decoded_path.trim_start_matches('/');
        let mut clean = PathBuf::new();
        for component in Path::new(trimmed).components() {
            match component {
                Component::Normal(part) => clean.push(part),
                Component::CurDir => {}
                Component::ParentDir | Component::RootDir | Component::Prefix(_) => return None,
            }
        }
        if clean.as_os_str().is_empty() {
            clean.push("index.html");
        }
        let text = clean.to_string_lossy().replace('\\', "/");
        if let Some(rest) = text.strip_prefix("office/") {
            return Self::resolve_in(&self.office_dir, Path::new(rest));
        }
        if let Some(rest) = text.strip_prefix("app/") {
            return Self::resolve_in(&self.app_dir, Path::new(rest));
        }
        if let Some(rest) = text.strip_prefix("data/") {
            // The editor and the Office add-ins load `./data/...`, which is
            // `app/data/...` when the app directory is the document root.
            if let Some(found) = Self::resolve_in(&self.app_dir.join("data"), Path::new(rest)) {
                return Some(found);
            }
            return Self::resolve_in(&self.data_dir, Path::new(rest));
        }
        Self::resolve_in(&self.app_dir, &clean)
    }

    /// Serve a GET or HEAD request for a static file.
    pub fn serve(&self, request: &Request) -> Response {
        if request.method != "GET" && request.method != "HEAD" {
            return crate::router::method_not_allowed("GET, HEAD");
        }
        let decoded = request.decoded_path();
        if decoded.contains('\0') || decoded.contains('\\') {
            return crate::router::error_json(400, "bad_request", "Invalid request path");
        }
        if let Some(rest) = decoded.strip_prefix("/presets/") {
            return match self.read_preset(&percent_decode(rest)) {
                Ok(bytes) => {
                    let mut response = Response::bytes(200, "text/plain; charset=utf-8", bytes);
                    response.headers.set("Cache-Control", "no-cache");
                    response.headers.set("X-Content-Type-Options", "nosniff");
                    response
                }
                Err((status, message)) => crate::router::error_json(status, "preset_error", &message),
            };
        }
        let (_, resolved) = match self.resolve_target(&decoded) {
            Some(pair) => pair,
            None => return crate::router::error_json(404, "not_found", "Not found"),
        };
        let meta = match std::fs::metadata(&resolved) {
            Ok(meta) => meta,
            Err(_) => return crate::router::error_json(404, "not_found", "Not found"),
        };
        let modified = meta
            .modified()
            .ok()
            .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let mtime_nanos = meta
            .modified()
            .ok()
            .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let is_service_worker = resolved.file_name().map(|n| n == "sw.js").unwrap_or(false);

        let (data, etag) = if is_service_worker {
            let source = std::fs::read_to_string(&resolved).unwrap_or_default();
            let patched = patch_service_worker(&source);
            let etag = format!("\"{}\"", &sha256_hex(patched.as_bytes())[..24]);
            (patched.into_bytes(), etag)
        } else {
            let data = match std::fs::read(&resolved) {
                Ok(data) => data,
                Err(_) => return crate::router::error_json(403, "forbidden", "Cannot read file"),
            };
            let etag = format!("\"{:x}-{:x}\"", mtime_nanos, meta.len());
            (data, etag)
        };
        let last_modified = http_date(modified);

        // Conditional requests.
        if let Some(inm) = request.header("if-none-match") {
            let matched = inm.split(',').any(|candidate| {
                let candidate = candidate.trim();
                let candidate = candidate.strip_prefix("W/").unwrap_or(candidate);
                candidate == "*" || candidate.trim_matches('"') == etag.trim_matches('"')
            });
            if matched {
                let mut response = Response::new(304);
                response.headers.set("ETag", etag);
                response.headers.set("Last-Modified", last_modified);
                response.headers.set("Cache-Control", "no-cache");
                return response;
            }
        }
        if request.header("if-none-match").is_none() {
            if let Some(ims) = request.header("if-modified-since") {
                if let Some(since) = parse_http_date(ims) {
                    if modified <= since {
                        let mut response = Response::new(304);
                        response.headers.set("ETag", etag);
                        response.headers.set("Last-Modified", last_modified);
                        response.headers.set("Cache-Control", "no-cache");
                        return response;
                    }
                }
            }
        }

        let content_type = mime_for(&resolved);
        let total = data.len() as u64;
        let outcome = request
            .header("range")
            .map(|value| parse_range(value, total))
            .unwrap_or(RangeOutcome::Full);
        if outcome == RangeOutcome::Unsatisfiable {
            let mut response = Response::text(416, "text/plain; charset=utf-8", "Range Not Satisfiable");
            response.headers.set("Content-Range", format!("bytes */{total}"));
            response.headers.set("Accept-Ranges", "bytes");
            response.headers.set("ETag", etag);
            response.headers.set("Last-Modified", last_modified);
            response.headers.set("Cache-Control", "no-cache");
            response.headers.set("X-Content-Type-Options", "nosniff");
            return response;
        }
        let (status, body) = match outcome {
            RangeOutcome::Partial(start, end) => (
                206,
                data[start as usize..=end as usize].to_vec(),
            ),
            _ => (200, data),
        };
        let mut response = Response::bytes(status, content_type, body);
        if status == 206 {
            if let RangeOutcome::Partial(start, end) = outcome {
                response.headers.set("Content-Range", format!("bytes {start}-{end}/{total}"));
            }
        }
        response.headers.set("Accept-Ranges", "bytes");
        response.headers.set("ETag", etag);
        response.headers.set("Last-Modified", last_modified);
        response.headers.set("Cache-Control", "no-cache");
        response.headers.set("X-Content-Type-Options", "nosniff");
        if is_service_worker {
            response.headers.set("Service-Worker-Allowed", "/");
        }
        response
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mime_types_cover_the_app() {
        assert_eq!(mime_for(Path::new("a.html")), "text/html; charset=utf-8");
        assert_eq!(mime_for(Path::new("a.mjs")), "text/javascript; charset=utf-8");
        assert_eq!(mime_for(Path::new("a.svg")), "image/svg+xml");
        assert_eq!(mime_for(Path::new("a.webmanifest")), "application/manifest+json; charset=utf-8");
        assert_eq!(mime_for(Path::new("a.pptx")), "application/vnd.openxmlformats-officedocument.presentationml.presentation");
        assert_eq!(mime_for(Path::new("a.unknown")), "application/octet-stream");
    }

    #[test]
    fn byte_ranges_cover_partial_suffix_and_unsatisfiable_requests() {
        assert_eq!(parse_range("bytes=0-9", 100), RangeOutcome::Partial(0, 9));
        assert_eq!(parse_range("bytes=10-", 100), RangeOutcome::Partial(10, 99));
        assert_eq!(parse_range("bytes=-10", 100), RangeOutcome::Partial(90, 99));
        assert_eq!(parse_range("bytes=90-500", 100), RangeOutcome::Partial(90, 99));
        assert_eq!(parse_range("bytes=-500", 100), RangeOutcome::Partial(0, 99));
        assert_eq!(parse_range("bytes=100-", 100), RangeOutcome::Unsatisfiable);
        assert_eq!(parse_range("bytes=200-300", 100), RangeOutcome::Unsatisfiable);
        assert_eq!(parse_range("bytes=-0", 100), RangeOutcome::Unsatisfiable);
        assert_eq!(parse_range("bytes=0-0", 0), RangeOutcome::Unsatisfiable);
        // Malformed and multi-range values fall back to the full file.
        assert_eq!(parse_range("bytes=0-1,4-5", 100), RangeOutcome::Full);
        assert_eq!(parse_range("items=0-5", 100), RangeOutcome::Full);
        assert_eq!(parse_range("bytes=5-2", 100), RangeOutcome::Full);
        assert_eq!(parse_range("bytes=abc", 100), RangeOutcome::Full);
        assert_eq!(parse_range("bytes=", 100), RangeOutcome::Full);
    }

    #[test]
    fn service_worker_cache_is_versioned() {
        let source = "/* sw */\nconst CACHE = 'formularly-v0.2.0.0';\nconst CORE = [];\n";
        let patched = patch_service_worker(source);
        assert!(patched.contains(&format!(
            "const CACHE = 'formularly-v{}';",
            formularly_core::PRODUCT_VERSION
        )));
        assert!(patched.contains("const CORE = [];"));
        assert_eq!(service_worker_cache_name(), format!("formularly-v{}", formularly_core::PRODUCT_VERSION));
        let inserted = patch_service_worker("self.addEventListener('fetch', () => {});");
        assert!(inserted.starts_with(&format!("const CACHE = 'formularly-v{}';", formularly_core::PRODUCT_VERSION)));
    }
}
