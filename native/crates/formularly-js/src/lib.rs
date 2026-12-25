//! Embedded JavaScript runtime for the native application.
//!
//! The browser-side maths engine (LaTeX parsing, layout, SVG rendering, OMML
//! conversion, equation objects, calculator and chemistry) is bundled into
//! `engine_bundle.js` and evaluated inside QuickJS, so the native services and
//! the web app run the same code. The runtime lives on one dedicated thread;
//! callers send it closures and receive JSON text back.
//!
//! Two hosts are available:
//! - [`JsEngine`] evaluates the bundle in the embedded QuickJS runtime.
//!   This is the shipped runtime.
//! - [`NodeEngine`] evaluates the same bundle in a Node.js child process over
//!   a line-delimited JSON protocol. It is meant for development, parity
//!   checks and fallback diagnostics.
//!
//! Both implement [`MathEngine`] from `formularly-core` and the higher level
//! [`EngineExt`] API, which adds typed rendering (SVG, metrics in points,
//! Word/PowerPoint anchor, content hashes), canonical equation objects and
//! batch calls.

mod node;

pub use node::{locate_node, NodeEngine};

use formularly_core::engine::{CoreError, Result as CoreResult};
pub use formularly_core::engine::MathEngine;
use formularly_core::PRODUCT_VERSION;
use rquickjs::{Context, Function, Runtime};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fmt;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Mutex, OnceLock};
use std::thread::JoinHandle;

const BUNDLE: &str = include_str!("engine_bundle.js");

/// SHA-256 of the embedded engine bundle, lowercase hex.
pub fn bundle_sha256() -> &'static str {
    static HASH: OnceLock<String> = OnceLock::new();
    HASH.get_or_init(|| sha256_hex(BUNDLE.as_bytes()))
}

/// Size of the embedded engine bundle in bytes.
pub fn bundle_bytes() -> usize {
    BUNDLE.len()
}

pub(crate) fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut out = String::with_capacity(64);
    for byte in digest {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

// ---------------------------------------------------------------------------
// Errors and results
// ---------------------------------------------------------------------------

/// Error returned by the JavaScript engine or its transport.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EngineError {
    /// Machine-readable code (`EquationObjectError.code` or an engine code).
    pub code: Option<String>,
    /// Error class name from JavaScript.
    pub name: String,
    /// Human-readable message.
    pub message: String,
}

impl EngineError {
    pub fn new(code: impl Into<String>, message: impl Into<String>) -> Self {
        Self { code: Some(code.into()), name: "EngineError".to_string(), message: message.into() }
    }

    pub fn transport(message: impl Into<String>) -> Self {
        Self { code: None, name: "TransportError".to_string(), message: message.into() }
    }
}

impl fmt::Display for EngineError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match &self.code {
            Some(code) => write!(f, "{code}: {}", self.message),
            None => write!(f, "{}: {}", self.name, self.message),
        }
    }
}

impl std::error::Error for EngineError {}

impl From<serde_json::Error> for EngineError {
    fn from(err: serde_json::Error) -> Self {
        EngineError::new("json", err.to_string())
    }
}

impl From<EngineError> for CoreError {
    fn from(err: EngineError) -> Self {
        CoreError::new(err.to_string())
    }
}

/// Result type used by the engine host API.
pub type EngineResult<T> = std::result::Result<T, EngineError>;

pub(crate) fn error_from_value(error: Option<&Value>) -> EngineError {
    let Some(error) = error else {
        return EngineError::new("protocol", "engine call failed without details");
    };
    if let Some(text) = error.as_str() {
        return EngineError::new("protocol", text.to_string());
    }
    let name = error.get("name").and_then(Value::as_str).unwrap_or("Error").to_string();
    let code = error
        .get("code")
        .and_then(|code| if code.is_null() { None } else { code.as_str() })
        .map(|code| code.to_string());
    let message = error
        .get("message")
        .and_then(Value::as_str)
        .map(|message| message.to_string())
        .unwrap_or_else(|| error.to_string());
    EngineError { code, name, message }
}

fn decode_envelope(text: &str) -> EngineResult<Value> {
    let value: Value = serde_json::from_str(text)
        .map_err(|err| EngineError::new("protocol", format!("engine returned invalid JSON: {err}: {}", &text[..text.len().min(200)])))?;
    decode_item(&value)
}

pub(crate) fn decode_item(value: &Value) -> EngineResult<Value> {
    match value.get("ok").and_then(Value::as_bool) {
        Some(true) => Ok(value.get("value").cloned().unwrap_or(Value::Null)),
        _ => Err(error_from_value(value.get("error"))),
    }
}

// ---------------------------------------------------------------------------
// Typed results
// ---------------------------------------------------------------------------

/// Health and version handshake returned by an engine host.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct EngineHealth {
    pub ok: bool,
    pub engine: String,
    pub engine_version: String,
    pub product_version: String,
    pub version_match: bool,
    pub bundle_sha256: String,
    pub bundle_bytes: usize,
    pub runtime: String,
    pub payload_format: String,
    pub payload_version: u32,
    pub methods: Vec<String>,
}

impl EngineHealth {
    pub fn has_method(&self, method: &str) -> bool {
        self.methods.iter().any(|name| name == method)
    }
}

/// A rendered equation: SVG, metrics in points, OOXML anchor and content hashes.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct RenderedEquation {
    /// Canonical LaTeX produced by the parser.
    pub latex: String,
    /// `inline` or `display`.
    pub kind: String,
    /// Normalised style (`fontSize`, `color`).
    pub style: Value,
    /// Self-contained SVG markup in CSS pixels at 24 px per em.
    pub svg: String,
    /// Ink width in em.
    pub width_em: f64,
    /// Ink ascent + depth in em.
    pub height_em: f64,
    /// Ink depth below the baseline in em.
    pub depth_em: f64,
    /// Render record (`width_pt`, `height_pt`, `depth_pt`, `dpi`, `width_emu`, ...).
    pub render: Value,
    /// OOXML/Word anchor (`positionHalfpoints`, `baseline16ths`, `widthEmu`, ...).
    pub anchor: Value,
    /// Content hashes (`ast`, `semantic`, `format`).
    pub hashes: Value,
    /// Normalised equation AST.
    pub ast: Value,
    /// Parser warnings (empty when the input parsed cleanly).
    #[serde(default)]
    pub warnings: Vec<String>,
    /// Original LaTeX source text, when the equation was parsed from LaTeX.
    #[serde(default)]
    pub source: Option<String>,
}

fn number_at(value: &Value, key: &str) -> f64 {
    value.get(key).and_then(Value::as_f64).unwrap_or(0.0)
}

fn int_at(value: &Value, key: &str) -> i64 {
    value.get(key).and_then(Value::as_i64).unwrap_or(0)
}

impl RenderedEquation {
    pub fn width_pt(&self) -> f64 { number_at(&self.render, "width_pt") }
    pub fn height_pt(&self) -> f64 { number_at(&self.render, "height_pt") }
    pub fn depth_pt(&self) -> f64 { number_at(&self.render, "depth_pt") }
    pub fn font_size_pt(&self) -> f64 { number_at(&self.render, "font_size_pt") }
    pub fn dpi(&self) -> u32 { self.render.get("dpi").and_then(Value::as_u64).unwrap_or(0) as u32 }
    pub fn width_emu(&self) -> i64 { int_at(&self.render, "width_emu") }
    pub fn height_emu(&self) -> i64 { int_at(&self.render, "height_emu") }
    pub fn baseline_half_points(&self) -> i64 { int_at(&self.render, "baseline_half_points") }
    pub fn picture_width_pt(&self) -> f64 { number_at(&self.anchor, "widthPt") }
    pub fn picture_height_pt(&self) -> f64 { number_at(&self.anchor, "pictureHeightPt") }
    pub fn ascent_pt(&self) -> f64 { number_at(&self.anchor, "ascentPt") }
    pub fn descent_pt(&self) -> f64 { number_at(&self.anchor, "descentPt") }
    pub fn pad_bottom_pt(&self) -> f64 { number_at(&self.anchor, "padBottomPt") }
    /// Signed Word `w:position` value in half-points (negative lowers the run).
    pub fn position_half_points(&self) -> i64 { int_at(&self.anchor, "positionHalfpoints") }
    /// Baseline distance above the picture bottom in 1/16 pt.
    pub fn baseline_16ths(&self) -> i64 { int_at(&self.anchor, "baseline16ths") }
    pub fn dxa_orig(&self) -> i64 { int_at(&self.anchor, "dxaOrig") }
    pub fn dya_orig(&self) -> i64 { int_at(&self.anchor, "dyaOrig") }
    pub fn exact_baseline(&self) -> bool {
        self.anchor.get("exactBaseline").and_then(Value::as_bool).unwrap_or(false)
    }
    pub fn vml_style(&self) -> String {
        self.anchor.get("vmlStyle").and_then(Value::as_str).unwrap_or("").to_string()
    }
    pub fn ast_hash(&self) -> &str {
        self.hashes.get("ast").and_then(Value::as_str).unwrap_or("")
    }
    pub fn semantic_hash(&self) -> &str {
        self.hashes.get("semantic").and_then(Value::as_str).unwrap_or("")
    }
    pub fn format_hash(&self) -> &str {
        self.hashes.get("format").and_then(Value::as_str).unwrap_or("")
    }
}

/// Canonical equation object and its canonical JSON text.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct EquationObject {
    pub object: Value,
    pub canonical: String,
}

impl EquationObject {
    pub fn id(&self) -> &str {
        self.object.get("id").and_then(Value::as_str).unwrap_or("")
    }
    pub fn latex(&self) -> &str {
        self.object.get("latex").and_then(Value::as_str).unwrap_or("")
    }
    pub fn rev(&self) -> i64 {
        self.object.get("rev").and_then(Value::as_i64).unwrap_or(0)
    }
}

/// Result of updating an equation object.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct UpdateResult {
    pub object: Value,
    pub canonical: String,
    pub changed: bool,
    pub format_changed: bool,
    pub metadata_changed: bool,
    pub revision_bumped: bool,
    pub previous_rev: u64,
}

/// A single render request for batch calls.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
pub struct RenderRequest {
    pub latex: String,
    #[serde(default)]
    pub options: Value,
}

/// A generic engine method call for batch execution.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct InvokeRequest {
    pub method: String,
    #[serde(default)]
    pub args: Vec<String>,
}

/// Render cache counters.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
pub struct CacheStats {
    pub hits: u64,
    pub misses: u64,
    pub entries: usize,
}

// ---------------------------------------------------------------------------
// Backend trait and shared high-level API
// ---------------------------------------------------------------------------

/// Low-level transport implemented by every engine host.
pub trait EngineBackend: Send + Sync {
    /// Call one method of the engine bundle and return its unwrapped value.
    fn invoke_backend(&self, method: &str, args: Vec<String>) -> EngineResult<Value>;
    /// Runtime name (`quickjs` or `node`).
    fn runtime_name(&self) -> &'static str;
    /// SHA-256 of the bundle the host executes.
    fn bundle_sha256_hex(&self) -> &'static str;
    /// Size of that bundle in bytes.
    fn bundle_len(&self) -> usize;
}

fn options_arg(options: &Value) -> EngineResult<String> {
    if options.is_null() {
        Ok("{}".to_string())
    } else {
        Ok(serde_json::to_string(options)?)
    }
}

fn rendered_from_value(value: Value) -> EngineResult<RenderedEquation> {
    serde_json::from_value(value).map_err(|err| EngineError::new("protocol", format!("invalid render result: {err}")))
}

fn equation_object_from_value(value: Value) -> EngineResult<EquationObject> {
    serde_json::from_value(value).map_err(|err| EngineError::new("protocol", format!("invalid equation object result: {err}")))
}

fn expect_string(value: Value) -> EngineResult<String> {
    match value {
        Value::String(text) => Ok(text),
        other => Err(EngineError::new("protocol", format!("expected a string result, got {other}"))),
    }
}

fn mtef_carrier_json(carrier: &Value) -> EngineResult<String> {
    match carrier {
        Value::String(text) => Ok(text.clone()),
        other => Ok(serde_json::to_string(other)?),
    }
}

fn base64_encode(bytes: &[u8]) -> String {
    use base64::Engine as _;
    base64::engine::general_purpose::STANDARD.encode(bytes)
}

fn base64_decode(text: &str) -> EngineResult<Vec<u8>> {
    use base64::Engine as _;
    base64::engine::general_purpose::STANDARD
        .decode(text.trim())
        .map_err(|err| EngineError::new("protocol", format!("invalid base64 payload: {err}")))
}

/// High-level API shared by all engine hosts.
pub trait EngineExt: EngineBackend {
    fn health(&self) -> EngineResult<EngineHealth> {
        let value = self.invoke_backend("health", Vec::new())?;
        let engine_version = value.get("version").and_then(Value::as_str).unwrap_or("").to_string();
        let mut methods: Vec<String> = value
            .get("methods")
            .and_then(Value::as_array)
            .map(|items| items.iter().filter_map(|item| item.as_str().map(String::from)).collect())
            .unwrap_or_default();
        methods.sort();
        let version_match = engine_version == PRODUCT_VERSION;
        let ok = value.get("ok").and_then(Value::as_bool).unwrap_or(false) && version_match;
        Ok(EngineHealth {
            ok,
            engine: value.get("engine").and_then(Value::as_str).unwrap_or("formularly-js").to_string(),
            engine_version,
            product_version: PRODUCT_VERSION.to_string(),
            version_match,
            bundle_sha256: self.bundle_sha256_hex().to_string(),
            bundle_bytes: self.bundle_len(),
            runtime: self.runtime_name().to_string(),
            payload_format: value
                .get("payloadFormat")
                .and_then(Value::as_str)
                .unwrap_or("formularly-equation")
                .to_string(),
            payload_version: value.get("payloadVersion").and_then(Value::as_u64).unwrap_or(1) as u32,
            methods,
        })
    }

    fn invoke(&self, method: &str, args: &[String]) -> EngineResult<Value> {
        self.invoke_backend(method, args.to_vec())
    }

    fn invoke_batch(&self, requests: &[InvokeRequest]) -> EngineResult<Vec<EngineResult<Value>>> {
        let payload = serde_json::to_string(requests)?;
        let value = self.invoke_backend("batch", vec![payload])?;
        let items = value
            .as_array()
            .ok_or_else(|| EngineError::new("protocol", "batch response is not an array"))?;
        Ok(items.iter().map(decode_item).collect())
    }

    fn render_equation(&self, latex: &str, options: &Value) -> EngineResult<RenderedEquation> {
        let value = self.invoke_backend("renderEquation", vec![latex.to_string(), options_arg(options)?])?;
        rendered_from_value(value)
    }

    fn render_latex(&self, latex: &str, options: &Value) -> EngineResult<RenderedEquation> {
        self.render_equation(latex, options)
    }

    fn render_ast(&self, ast: &Value, options: &Value) -> EngineResult<RenderedEquation> {
        let value = self.invoke_backend("renderAst", vec![serde_json::to_string(ast)?, options_arg(options)?])?;
        rendered_from_value(value)
    }

    fn render_batch(&self, requests: &[RenderRequest]) -> Vec<EngineResult<RenderedEquation>> {
        if requests.is_empty() {
            return Vec::new();
        }
        let calls: Vec<InvokeRequest> = requests
            .iter()
            .map(|request| InvokeRequest {
                method: "renderEquation".to_string(),
                args: vec![
                    request.latex.clone(),
                    options_arg(&request.options).unwrap_or_else(|_| "{}".to_string()),
                ],
            })
            .collect();
        match self.invoke_batch(&calls) {
            Ok(items) => items.into_iter().map(|item| item.and_then(rendered_from_value)).collect(),
            Err(err) => requests.iter().map(|_| Err(err.clone())).collect(),
        }
    }

    fn build_equation_object(&self, input: &str, options: &Value) -> EngineResult<EquationObject> {
        let value = self.invoke_backend("buildEquationObject", vec![input.to_string(), options_arg(options)?])?;
        equation_object_from_value(value)
    }

    fn build_equation_object_from_ast(&self, ast: &Value, options: &Value) -> EngineResult<EquationObject> {
        self.build_equation_object(&serde_json::to_string(ast)?, options)
    }

    fn parse_equation_object(&self, input: &str, options: &Value) -> EngineResult<EquationObject> {
        let value = self.invoke_backend("parseEquationObject", vec![input.to_string(), options_arg(options)?])?;
        equation_object_from_value(value)
    }

    fn try_parse_equation_object(&self, input: &str, options: &Value) -> EngineResult<Value> {
        self.invoke_backend("tryParseEquationObject", vec![input.to_string(), options_arg(options)?])
    }

    fn verify_equation_object(&self, input: &str, options: &Value) -> EngineResult<Value> {
        self.invoke_backend("verifyEquationObject", vec![input.to_string(), options_arg(options)?])
    }

    fn update_equation_object(&self, existing: &str, ast_input: &str, options: &Value) -> EngineResult<UpdateResult> {
        let value = self.invoke_backend(
            "updateEquationObject",
            vec![existing.to_string(), ast_input.to_string(), options_arg(options)?],
        )?;
        serde_json::from_value(value).map_err(|err| EngineError::new("protocol", format!("invalid update result: {err}")))
    }

    fn duplicate_equation_object(&self, existing: &str, options: &Value) -> EngineResult<EquationObject> {
        let value = self.invoke_backend("duplicateEquationObject", vec![existing.to_string(), options_arg(options)?])?;
        equation_object_from_value(value)
    }

    fn embed_equation_in_svg(&self, svg: &str, object: &str) -> EngineResult<Value> {
        self.invoke_backend("embedEquationInSvg", vec![svg.to_string(), object.to_string()])
    }

    fn extract_equation_from_svg(&self, svg: &str) -> EngineResult<Value> {
        self.invoke_backend("extractEquationFromSvg", vec![svg.to_string()])
    }

    fn extract_equation_from_text(&self, text: &str) -> EngineResult<Value> {
        self.invoke_backend("extractEquationFromText", vec![text.to_string()])
    }

    fn equation_to_office_meta(&self, object: &str, options: &Value) -> EngineResult<Value> {
        self.invoke_backend("equationToOfficeMeta", vec![object.to_string(), options_arg(options)?])
    }

    fn describe_equation_object(&self, object: &str) -> EngineResult<Value> {
        self.invoke_backend("describeEquationObject", vec![object.to_string()])
    }

    fn to_word_omml(&self, input: &str, options: &Value) -> EngineResult<Value> {
        self.invoke_backend("toWordOmml", vec![input.to_string(), options_arg(options)?])
    }

    /// Parse an MTEF byte stream: header, definitions, preferences and record count.
    fn mtef_parse(&self, mtef: &[u8]) -> EngineResult<Value> {
        self.invoke_backend("mtefParse", vec![base64_encode(mtef)])
    }

    /// Convert MTEF bytes (raw, Equation Native or wrapped) to Formularly's AST.
    fn mtef_to_ast(&self, mtef: &[u8], options: &Value) -> EngineResult<Value> {
        self.invoke_backend("mtefToAst", vec![base64_encode(mtef), options_arg(options)?])
    }

    /// Convert MTEF bytes to Formularly's LaTeX linearisation.
    fn mtef_to_latex(&self, mtef: &[u8], options: &Value) -> EngineResult<String> {
        let value = self.invoke_backend("mtefToLatex", vec![base64_encode(mtef), options_arg(options)?])?;
        expect_string(value)
    }

    /// Read the MTEF copy from the AppsMFCC comment of a DSMT WMF preview.
    fn mtef_extract_from_wmf(&self, wmf: &[u8]) -> EngineResult<Option<Vec<u8>>> {
        let value = self.invoke_backend("mtefExtractFromWmf", vec![base64_encode(wmf)])?;
        let text = expect_string(value)?;
        if text.is_empty() {
            Ok(None)
        } else {
            base64_decode(&text).map(Some)
        }
    }

    /// Convert a DSMT object carrier (`{oleBase64, wmfBase64, mtefBase64, ...}`)
    /// into a sealed Formularly equation object.
    fn mtef_convert_object(&self, carrier: &Value, options: &Value) -> EngineResult<Value> {
        self.invoke_backend(
            "mtefConvertObject",
            vec![mtef_carrier_json(carrier)?, options_arg(options)?],
        )
    }

    /// List the DSMT objects in a package entry map (`{part: base64}`).
    fn mtef_scan_package(&self, entries: &Value) -> EngineResult<Value> {
        self.invoke_backend("mtefScanPackage", vec![serde_json::to_string(entries)?])
    }

    /// Convert every DSMT object in a package entry map to a sealed equation object.
    fn mtef_convert_package(&self, entries: &Value, options: &Value) -> EngineResult<Value> {
        self.invoke_backend(
            "mtefConvertPackage",
            vec![serde_json::to_string(entries)?, options_arg(options)?],
        )
    }

    fn canonical_json(&self, value: &Value) -> EngineResult<String> {
        expect_string(self.invoke_backend("canonicalJson", vec![serde_json::to_string(value)?])?)
    }

    fn parse_latex_info(&self, latex: &str, options: &Value) -> EngineResult<Value> {
        self.invoke_backend("parseLatexInfo", vec![latex.to_string(), options_arg(options)?])
    }

    fn plain_text(&self, ast: &Value) -> EngineResult<String> {
        expect_string(self.invoke_backend("plainText", vec![serde_json::to_string(ast)?])?)
    }

    fn count_nodes(&self, ast: &Value) -> EngineResult<u64> {
        let value = self.invoke_backend("countNodes", vec![serde_json::to_string(ast)?])?;
        value
            .as_u64()
            .ok_or_else(|| EngineError::new("protocol", format!("countNodes returned {value}")))
    }

    fn engine_version(&self) -> EngineResult<String> {
        let value = self.invoke_backend("version", Vec::new())?;
        expect_string(value)
    }
}

impl<T: EngineBackend + ?Sized> EngineExt for T {}

// ---------------------------------------------------------------------------
// QuickJS engine
// ---------------------------------------------------------------------------

type Job = Box<dyn FnOnce(&rquickjs::Ctx<'_>) -> rquickjs::Result<String> + Send>;
type Reply = Sender<std::result::Result<String, String>>;

/// A [`MathEngine`] backed by the embedded QuickJS runtime.
pub struct JsEngine {
    tx: Sender<(Job, Reply)>,
    _worker: JoinHandle<()>,
    cache: Mutex<RenderCache>,
}

#[derive(Debug, Default)]
struct RenderCache {
    entries: HashMap<String, RenderedEquation>,
    hits: u64,
    misses: u64,
}

fn eval_invoke(ctx: &rquickjs::Ctx<'_>, method: String, args_json: String) -> rquickjs::Result<String> {
    let function: Function = ctx.eval("FormularlyEngine.invoke".to_string())?;
    function.call::<_, String>((method, args_json))
}

impl JsEngine {
    /// Start the bundled engine and verify its version against the product.
    pub fn new() -> EngineResult<Self> {
        let (tx, rx) = channel::<(Job, Reply)>();
        let (ready_tx, ready_rx) = channel::<std::result::Result<(), String>>();
        let worker = std::thread::Builder::new()
            .name("formularly-js".into())
            .spawn(move || {
                let rt = match Runtime::new() {
                    Ok(rt) => rt,
                    Err(err) => {
                        let _ = ready_tx.send(Err(format!("js runtime: {err}")));
                        return;
                    }
                };
                let ctx = match Context::full(&rt) {
                    Ok(ctx) => ctx,
                    Err(err) => {
                        let _ = ready_tx.send(Err(format!("js context: {err}")));
                        return;
                    }
                };
                if let Err(err) = ctx.with(|ctx| ctx.eval::<(), _>(BUNDLE.to_string())) {
                    let _ = ready_tx.send(Err(format!("js bundle: {err}")));
                    return;
                }
                let _ = ready_tx.send(Ok(()));
                while let Ok((job, reply)) = rx.recv() {
                    let result = ctx.with(|ctx| job(&ctx)).map_err(|err| err.to_string());
                    let _ = reply.send(result);
                }
            })
            .map_err(|err| EngineError::new("runtime", format!("js worker: {err}")))?;
        match ready_rx.recv() {
            Ok(Ok(())) => {}
            Ok(Err(message)) => return Err(EngineError::new("runtime", message)),
            Err(_) => return Err(EngineError::new("runtime", "js worker stopped before starting")),
        }
        let engine = Self { tx, _worker: worker, cache: Mutex::new(RenderCache::default()) };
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

    fn run<F>(&self, job: F) -> std::result::Result<String, String>
    where
        F: FnOnce(&rquickjs::Ctx<'_>) -> rquickjs::Result<String> + Send + 'static,
    {
        let (reply_tx, reply_rx) = channel::<std::result::Result<String, String>>();
        self.tx
            .send((Box::new(job), reply_tx))
            .map_err(|_| "js engine is not running".to_string())?;
        match reply_rx.recv() {
            Ok(Ok(text)) => Ok(text),
            Ok(Err(err)) => Err(format!("js: {err}")),
            Err(_) => Err("js engine closed".to_string()),
        }
    }

    /// Render an equation and cache the result by LaTeX text and options.
    pub fn render_cached(&self, latex: &str, options: &Value) -> EngineResult<RenderedEquation> {
        let key = format!("{latex}\u{1f}{}", options_arg(options)?);
        {
            let mut cache = self.cache.lock().map_err(|_| EngineError::new("cache", "render cache is poisoned"))?;
            if let Some(hit) = cache.entries.get(&key).cloned() {
                cache.hits += 1;
                return Ok(hit);
            }
            cache.misses += 1;
        }
        let rendered = <Self as EngineExt>::render_equation(self, latex, options)?;
        if let Ok(mut cache) = self.cache.lock() {
            cache.entries.insert(key, rendered.clone());
        }
        Ok(rendered)
    }

    pub fn cache_stats(&self) -> CacheStats {
        match self.cache.lock() {
            Ok(cache) => CacheStats { hits: cache.hits, misses: cache.misses, entries: cache.entries.len() },
            Err(_) => CacheStats { hits: 0, misses: 0, entries: 0 },
        }
    }

    pub fn clear_cache(&self) {
        if let Ok(mut cache) = self.cache.lock() {
            cache.entries.clear();
            cache.hits = 0;
            cache.misses = 0;
        }
    }
}

impl EngineBackend for JsEngine {
    fn invoke_backend(&self, method: &str, args: Vec<String>) -> EngineResult<Value> {
        let method = method.to_string();
        let args_json = serde_json::to_string(&args)?;
        let text = self
            .run(move |ctx| eval_invoke(ctx, method, args_json))
            .map_err(EngineError::transport)?;
        decode_envelope(&text)
    }

    fn runtime_name(&self) -> &'static str {
        "quickjs"
    }

    fn bundle_sha256_hex(&self) -> &'static str {
        bundle_sha256()
    }

    fn bundle_len(&self) -> usize {
        bundle_bytes()
    }
}

/// A fixed-size pool of QuickJS engines for concurrent callers.
pub struct JsEnginePool {
    engines: Vec<JsEngine>,
    next: AtomicUsize,
}

impl JsEnginePool {
    pub fn new(size: usize) -> EngineResult<Self> {
        let size = size.max(1);
        let mut engines = Vec::with_capacity(size);
        for _ in 0..size {
            engines.push(JsEngine::new()?);
        }
        Ok(Self { engines, next: AtomicUsize::new(0) })
    }

    pub fn size(&self) -> usize {
        self.engines.len()
    }

    pub fn engine(&self) -> &JsEngine {
        let index = self.next.fetch_add(1, Ordering::Relaxed) % self.engines.len();
        &self.engines[index]
    }

    pub fn health_all(&self) -> Vec<EngineResult<EngineHealth>> {
        self.engines.iter().map(|engine| <JsEngine as EngineExt>::health(engine)).collect()
    }

    pub fn render_equation(&self, latex: &str, options: &Value) -> EngineResult<RenderedEquation> {
        self.engine().render_equation(latex, options)
    }

    pub fn render_cached(&self, latex: &str, options: &Value) -> EngineResult<RenderedEquation> {
        self.engine().render_cached(latex, options)
    }

    pub fn cache_stats(&self) -> Vec<CacheStats> {
        self.engines.iter().map(|engine| engine.cache_stats()).collect()
    }
}

// ---------------------------------------------------------------------------
// MathEngine implementations shared by both hosts
// ---------------------------------------------------------------------------

macro_rules! impl_math_engine {
    ($ty:ty) => {
        impl MathEngine for $ty {
            fn parse_latex(&self, latex: &str) -> CoreResult<Value> {
                self.invoke_backend("parseLatex", vec![latex.to_string(), String::new()]).map_err(CoreError::from)
            }

            fn to_latex(&self, ast: &Value) -> CoreResult<String> {
                let ast_json = serde_json::to_string(ast).map_err(CoreError::from)?;
                let value = self
                    .invoke_backend("toLatex", vec![ast_json, String::new()])
                    .map_err(CoreError::from)?;
                expect_string(value).map_err(CoreError::from)
            }

            fn normalize_ast(&self, ast: &Value) -> CoreResult<Value> {
                let ast_json = serde_json::to_string(ast).map_err(CoreError::from)?;
                self.invoke_backend("normalizeAst", vec![ast_json]).map_err(CoreError::from)
            }

            fn render_svg(&self, ast: &Value, opts: &Value) -> CoreResult<Value> {
                let ast_json = serde_json::to_string(ast).map_err(CoreError::from)?;
                let opts_json = if opts.is_null() { String::new() } else { serde_json::to_string(opts).map_err(CoreError::from)? };
                self.invoke_backend("renderSvg", vec![ast_json, opts_json]).map_err(CoreError::from)
            }

            fn layout(&self, ast: &Value, opts: &Value) -> CoreResult<Value> {
                let ast_json = serde_json::to_string(ast).map_err(CoreError::from)?;
                let opts_json = if opts.is_null() { String::new() } else { serde_json::to_string(opts).map_err(CoreError::from)? };
                self.invoke_backend("layout", vec![ast_json, opts_json]).map_err(CoreError::from)
            }

            fn omml_to_ast(&self, omml: &str) -> CoreResult<Value> {
                self.invoke_backend("ommlToAst", vec![omml.to_string(), String::new()]).map_err(CoreError::from)
            }

            fn ast_to_omml(&self, ast: &Value, display: bool) -> CoreResult<Value> {
                let ast_json = serde_json::to_string(ast).map_err(CoreError::from)?;
                let opts_json = json!({ "display": display }).to_string();
                self.invoke_backend("astToOmml", vec![ast_json, opts_json]).map_err(CoreError::from)
            }

            fn evaluate(&self, expr: &str) -> CoreResult<Value> {
                self.invoke_backend("evaluate", vec![expr.to_string(), String::new()]).map_err(CoreError::from)
            }

            fn chemistry(&self, action: &str, args: &Value) -> CoreResult<Value> {
                let args_json = if args.is_null() { "[]".to_string() } else { serde_json::to_string(args).map_err(CoreError::from)? };
                self.invoke_backend("chemistry", vec![action.to_string(), args_json]).map_err(CoreError::from)
            }

            fn linear_text(&self, ast: &Value) -> CoreResult<String> {
                let ast_json = serde_json::to_string(ast).map_err(CoreError::from)?;
                let value = self.invoke_backend("linearText", vec![ast_json]).map_err(CoreError::from)?;
                expect_string(value).map_err(CoreError::from)
            }

            fn engine_version(&self) -> CoreResult<String> {
                <Self as EngineExt>::engine_version(self).map_err(CoreError::from)
            }
        }
    };
}

impl_math_engine!(JsEngine);
impl_math_engine!(NodeEngine);

// ---------------------------------------------------------------------------
// Inherent convenience methods for both hosts
// ---------------------------------------------------------------------------

macro_rules! impl_engine_api {
    ($ty:ty) => {
        impl $ty {
            pub fn health(&self) -> $crate::EngineResult<$crate::EngineHealth> {
                <Self as $crate::EngineExt>::health(self)
            }

            pub fn invoke(&self, method: &str, args: &[String]) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::invoke(self, method, args)
            }

            pub fn invoke_batch(
                &self,
                requests: &[$crate::InvokeRequest],
            ) -> $crate::EngineResult<Vec<$crate::EngineResult<serde_json::Value>>> {
                <Self as $crate::EngineExt>::invoke_batch(self, requests)
            }

            pub fn render_equation(
                &self,
                latex: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::RenderedEquation> {
                <Self as $crate::EngineExt>::render_equation(self, latex, options)
            }

            pub fn render_latex(
                &self,
                latex: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::RenderedEquation> {
                <Self as $crate::EngineExt>::render_equation(self, latex, options)
            }

            pub fn render_ast(
                &self,
                ast: &serde_json::Value,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::RenderedEquation> {
                <Self as $crate::EngineExt>::render_ast(self, ast, options)
            }

            pub fn render_batch(
                &self,
                requests: &[$crate::RenderRequest],
            ) -> Vec<$crate::EngineResult<$crate::RenderedEquation>> {
                <Self as $crate::EngineExt>::render_batch(self, requests)
            }

            pub fn build_equation_object(
                &self,
                input: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::EquationObject> {
                <Self as $crate::EngineExt>::build_equation_object(self, input, options)
            }

            pub fn build_equation_object_from_ast(
                &self,
                ast: &serde_json::Value,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::EquationObject> {
                <Self as $crate::EngineExt>::build_equation_object_from_ast(self, ast, options)
            }

            pub fn parse_equation_object(
                &self,
                input: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::EquationObject> {
                <Self as $crate::EngineExt>::parse_equation_object(self, input, options)
            }

            pub fn try_parse_equation_object(
                &self,
                input: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::try_parse_equation_object(self, input, options)
            }

            pub fn verify_equation_object(
                &self,
                input: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::verify_equation_object(self, input, options)
            }

            pub fn update_equation_object(
                &self,
                existing: &str,
                ast_input: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::UpdateResult> {
                <Self as $crate::EngineExt>::update_equation_object(self, existing, ast_input, options)
            }

            pub fn duplicate_equation_object(
                &self,
                existing: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<$crate::EquationObject> {
                <Self as $crate::EngineExt>::duplicate_equation_object(self, existing, options)
            }

            pub fn embed_equation_in_svg(
                &self,
                svg: &str,
                object: &str,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::embed_equation_in_svg(self, svg, object)
            }

            pub fn extract_equation_from_svg(&self, svg: &str) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::extract_equation_from_svg(self, svg)
            }

            pub fn extract_equation_from_text(&self, text: &str) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::extract_equation_from_text(self, text)
            }

            pub fn equation_to_office_meta(
                &self,
                object: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::equation_to_office_meta(self, object, options)
            }

            pub fn describe_equation_object(&self, object: &str) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::describe_equation_object(self, object)
            }

            pub fn to_word_omml(
                &self,
                input: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::to_word_omml(self, input, options)
            }

            pub fn mtef_parse(&self, mtef: &[u8]) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::mtef_parse(self, mtef)
            }

            pub fn mtef_to_ast(
                &self,
                mtef: &[u8],
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::mtef_to_ast(self, mtef, options)
            }

            pub fn mtef_to_latex(
                &self,
                mtef: &[u8],
                options: &serde_json::Value,
            ) -> $crate::EngineResult<String> {
                <Self as $crate::EngineExt>::mtef_to_latex(self, mtef, options)
            }

            pub fn mtef_extract_from_wmf(&self, wmf: &[u8]) -> $crate::EngineResult<Option<Vec<u8>>> {
                <Self as $crate::EngineExt>::mtef_extract_from_wmf(self, wmf)
            }

            pub fn mtef_convert_object(
                &self,
                carrier: &serde_json::Value,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::mtef_convert_object(self, carrier, options)
            }

            pub fn mtef_scan_package(
                &self,
                entries: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::mtef_scan_package(self, entries)
            }

            pub fn mtef_convert_package(
                &self,
                entries: &serde_json::Value,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::mtef_convert_package(self, entries, options)
            }

            pub fn canonical_json(&self, value: &serde_json::Value) -> $crate::EngineResult<String> {
                <Self as $crate::EngineExt>::canonical_json(self, value)
            }

            pub fn parse_latex_info(
                &self,
                latex: &str,
                options: &serde_json::Value,
            ) -> $crate::EngineResult<serde_json::Value> {
                <Self as $crate::EngineExt>::parse_latex_info(self, latex, options)
            }

            pub fn plain_text(&self, ast: &serde_json::Value) -> $crate::EngineResult<String> {
                <Self as $crate::EngineExt>::plain_text(self, ast)
            }

            pub fn count_nodes(&self, ast: &serde_json::Value) -> $crate::EngineResult<u64> {
                <Self as $crate::EngineExt>::count_nodes(self, ast)
            }

            pub fn engine_version(&self) -> $crate::EngineResult<String> {
                <Self as $crate::EngineExt>::engine_version(self)
            }
        }
    };
}

impl_engine_api!(JsEngine);
impl_engine_api!(NodeEngine);

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn engine_reports_version() {
        let engine = JsEngine::new().expect("engine");
        assert_eq!(engine.engine_version().unwrap(), "0.4.1.0");
    }

    #[test]
    fn parses_renders_and_serialises_latex() {
        let engine = JsEngine::new().expect("engine");
        let ast = engine.parse_latex(r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}").unwrap();
        assert_eq!(ast["type"], "math");
        assert!(ast["children"].as_array().map(|a| !a.is_empty()).unwrap_or(false));
        let back = engine.to_latex(&ast).unwrap();
        assert!(back.contains("\\frac"), "{back}");
        let svg = engine.render_svg(&ast, &json!({"fontSize": 24})).unwrap();
        let text = svg["svg"].as_str().unwrap_or("");
        assert!(text.starts_with("<svg"), "{}", &text[..80.min(text.len())]);
    }

    #[test]
    fn evaluates_calculator_expressions() {
        let engine = JsEngine::new().expect("engine");
        let res = engine.evaluate("1/3 + 1/6").unwrap();
        assert_eq!(res["ok"], true);
        assert_eq!(res["exact"], "1/2");
        let solved = engine.evaluate("x^2-5x+6=0").unwrap();
        assert_eq!(solved["ok"], true);
    }

    #[test]
    fn converts_omml_round_trip() {
        let engine = JsEngine::new().expect("engine");
        let ast = engine.parse_latex(r"\frac{1}{2}").unwrap();
        let omml = engine.ast_to_omml(&ast, true).unwrap();
        let xml = omml["xml"].as_str().or(omml["omml"].as_str()).unwrap_or("");
        assert!(xml.contains("oMath"), "{xml}");
        let back = engine.omml_to_ast(xml).unwrap();
        assert!(back.is_object() || back.is_array(), "{back}");
    }

    #[test]
    fn calls_chemistry_functions() {
        let engine = JsEngine::new().expect("engine");
        let res = engine.chemistry("empiricalFormula", &json!(["C6H12O6"])).unwrap();
        assert!(res.is_object() || res.is_string(), "{res}");
    }
}
