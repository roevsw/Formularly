# Architecture

Formularly 0.4.1.0 is a native Rust application around one JavaScript maths engine. The Rust binary serves the web app and the Office add-ins, reads and writes Word, PowerPoint and OpenDocument files, draws equation pictures, runs the MCP server and hosts the JavaScript engine through QuickJS. The shipped application contains no Python; the Python package under `equation_editor/` stays in the repository only as a development parity harness.

## Overview

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Hosts                                                                        │
│  Browser / PWA (app/)  ·  Office.js add-ins (office/)  ·  MCP clients        │
│  Word / PowerPoint (OLE double-click)  ·  LibreOffice UNO  ·  Google Docs    │
└───────────────┬──────────────────────────────────────────────────────────────┘
                │ HTTP /api/* and static files · JSON-RPC /mcp · SSE /api/handoff/*
┌───────────────▼──────────────────────────────────────────────────────────────┐
│ formularly (native Rust binary, native/crates)                               │
│  formularly-cli     subcommands: serve, export, convert, inspect, validate,  │
│                     renumber, format, reconcile, mcp, open, office, selftest │
│  formularly-server  HTTP API, static app/ office/ data/, cache headers, TLS,  │
│                     opening/handoff tokens, single-instance lock             │
│  formularly-mcp     JSON-RPC 2.0 over stdio and HTTP, 43 tools, resources    │
│  formularly-core    MathEngine trait, PRODUCT_VERSION 0.4.1.0, shared types  │
│  formularly-js      QuickJS (rquickjs) host for the bundled app/js/core      │
│  formularly-picture SVG→PNG (resvg/tiny-skia), EMF/WMF writers, metadata     │
│  formularly-ooxml   OPC/ZIP, DOCX/PPTX/ODT readers+writers, own equations    │
│  formularly-ole     CFB compound files, Formularly.Equation, Windows OLE COM │
│  formularly-window  native window host (WebView2/WKWebView/WebKitGTK)        │
│  formularly-desktop desktop shell, single instance, links and equations      │
└───────────────┬──────────────────────────────────────────────────────────────┘
                │ scripts/build_js_bundle.mjs (dependency-free bundler → IIFE bundle)
┌───────────────▼──────────────────────────────────────────────────────────────┐
│ app/js/core — the single maths, chemistry, layout and render engine           │
│  ast.js · latex.js · mathml.js · omml.js · unicodemath.js · asciimath.js      │
│  layout.js · render.js · styled.js · metrics.js · eqpicture.js                │
│  calc-engine.js · calculator/* · cas/* · solver/* · units.js · constants.js   │
│  chemistry-engine.js · reaction*.js · balance-core.js · thermo.js · …         │
│  equation-object.js · formularly-clipboard.js · tdl.js · collab.js · plugins  │
└──────────────────────────────────────────────────────────────────────────────┘
```

## Design rules

* **One maths engine.** Everything that computes, parses, lays out, renders or balances runs in `app/js/core` — in the browser, in the add-ins and, through QuickJS, inside the native binary. There is no second implementation of the calculator or chemistry engine in the shipped application.
* **Rust for everything native.** HTTP, MCP, OOXML/ZIP, CFB/OLE, PNG/EMF/WMF, TLS, tokens, the Windows COM server and the launchers are Rust. The `MathEngine` trait in `formularly-core` is the only door from Rust into the JavaScript engine, so the file-format crates compile without a JavaScript runtime or a C toolchain.
* **JSON at the boundary.** Every `MathEngine` method takes and returns `serde_json::Value`; the JavaScript side serialises with `JSON.stringify` and parses with `JSON.parse`. Errors cross the boundary as `CoreError` with the engine's message.
* **Stable formats.** The equation payload (`format: formularly-equation`, `version: 1`, validated by one shared validator that accepts `format_version` as an alias for old files), OOXML anchors, OLE streams and picture carriers keep their format versions from 0.3.0.0. Product version sites carry `0.4.1.0`; the Cargo workspace uses the semver-compatible `0.4.1` because Cargo requires three numeric components, and `formularly_core::PRODUCT_VERSION` is `"0.4.1.0"`.

## Native workspace and crates

The Cargo workspace lives at the repository root (`members = ["native/crates/*"]`, resolver 2, version `0.4.1`, edition 2021). `cargo build --release` produces `target/release/formularly` (`formularly.exe` on Windows) and `target/release/formularly-window` (`formularly-window.exe` on Windows).

| Crate | Responsibility |
|---|---|
| `formularly-core` | `PRODUCT_VERSION` (`0.4.1.0`) and `VERSION`; `MathEngine` trait; `CoreError`/`Result`; shared payload, hash and time helpers used by every other crate. |
| `formularly-js` | Embeds QuickJS through `rquickjs` 0.9 (`bindgen`, `loader`), evaluates the checked-in `engine_bundle.js` and implements `MathEngine`. Owns the DOM shim and module loader the bundle needs. |
| `formularly-picture` | Outline SVG → PNG rasterisation with `resvg`/`usvg`/`tiny-skia`; deterministic PNG encoding with `iTXt`/`tEXt` metadata; EMF and WMF vector writers carrying the Formularly comment record (baseline in 1/16 pt plus the JSON payload), with `EMR_POLYPOLYGON` records writing the total point count, polygon-count array and MS-EMF record size; picture inspection. |
| `formularly-ooxml` | OPC/ZIP package reader and writer, blank templates (from `equation_editor/eqbridge/templates/blank.docx` and `blank.pptx`), Word and PowerPoint own-equation writers and readers, legacy OMML scan/convert, ODF (`.odt`) writer and reader, and the document services (scan, validate, renumber, format, reconcile, fallbacks, xref). Also hosts the Rust ports of the semantic AST merge, archive/XML guard limits, streaming patcher and layout metrics. |
| `formularly-ole` | Compound File Binary (CFB v3/v4) reader/writer, `Formularly.Equation` object streams (`CompObj`, `Ole`, `ObjInfo`, `Formularly Equation`), OPC embedding parts, and the Windows COM/OLE server (`#[cfg(windows)]`): class factory on `/Embedding`, `IOleObject`, `IDataObject`, `IPersistStorage`. CLSID `{14209B92-0A1B-571E-AF61-84383679BB38}`, ProgID `Formularly.Equation`. |
| `formularly-server` | HTTP/1.1 server over `std::net` (optional `tls` feature: `rcgen` CA:FALSE leaf certificates with `rustls`): routing, one static-file implementation serving `app/`, `office/` and the app's `app/data` files under `/data/*` with `ETag`/`Last-Modified`/`304`, `Cache-Control: no-cache` and byte ranges (`206`/`416`), API (`no-store`), export endpoints, tool calls, opening and handoff routes (single-use `fq1` tokens, SSE, `activity`, `events`, document and ack), single-instance lock file and a quick port-in-use probe. |
| `formularly-mcp` | Model Context Protocol server: JSON-RPC 2.0 over stdio (newline and `Content-Length` framing) and HTTP (`POST /mcp`, `GET /health`, `GET /tools`), `initialize`, `tools/list`, `tools/call`, `resources/list`, `resources/read`, `prompts/list`, `prompts/get`, `ping`, protocol versions `2025-06-18`, `2025-03-26`, `2024-11-05`, `2024-10-07`, and the 43-tool runtime over the embedded engine and Rust data tables. |
| `formularly-cli` | The `formularly` binary (windowed subsystem on Windows; its standard handles are inherited or attached to the parent console without opening a console window) and the console-subsystem `formularly-console` companion installed as `formularly.com` for synchronous cmd/PowerShell use: argument parsing and every subcommand (`serve`, `export`, `convert`, `inspect`, `validate`, `renumber`, `format`, `reconcile`, `mcp`, `open`, `office`, `doctor`, `examples`, `selftest`, install helpers), plus `--version` and `--help`. |
| `formularly-window` | Native window host: one process owns every Formularly window for the session. It creates resizable windows with the application icon and title, hosts the web editor in the system web view (WebView2 on Windows, WKWebView on macOS, WebKitGTK 4.1 on Linux, through `tao` and `wry`), serves native Open/Save dialogs and printing (`rfd`), exposes the JavaScript bridge (`window.formularlyDesktop` and the message protocol in `bridge.rs`), creates additional windows for detached tools, and reports a missing web view runtime in an explicit error dialog. It never falls back to a browser window. |
| `formularly-window-ipc` | Window host record (`window-host.json`), loopback control channel with a per-host secret, single-host lock, launcher argument parsing, sibling program lookup and the local-service shutdown handshake shared by the command line, the desktop shell and the window host. |
| `formularly-uninstall-ca` | MSI deferred custom action DLL (`FormularlyRemoveData`) that removes `%LOCALAPPDATA%\Formularly\{ole,runtime,certificates}` during an uninstall with retries, verification, parent-only-if-empty removal, plain error text and `MsiProcessMessage` logging; portable deletion logic unit-tested on Linux. |
| `formularly-desktop` | Desktop shell: starts or reuses the embedded server on a free loopback port, hands `formularly://` links and `.eqe` equation files to the window host (focusing the open window or adding a window), enforces one instance, and leaves the default browser to the explicit web version. |

Each crate carries its unit and integration tests beside its sources (`src/` modules and `tests/`), run by `cargo test --workspace`.

## The embedded JavaScript engine

### Sources and bundle

`app/js/core/*` is plain ES-module JavaScript with no build step for the browser. For the native runtime `scripts/build_js_bundle.mjs` bundles one entry point with a dependency-free Node bundler (no npm packages):

* **Entry:** `native/crates/formularly-js/entry/engine_entry.js` imports the engine modules and assigns `globalThis.FormularlyEngine`.
* **Bundle:** `native/crates/formularly-js/src/engine_bundle.js` (IIFE with a small CommonJS-style module registry), checked in so `cargo build` needs no Node. `node scripts/build_js_bundle.mjs --check` rebuilds it in memory and exits non-zero when the checked-in file is stale.
* **No host dependencies:** the bundle must not import Node built-ins and must not touch `document`, `window`, canvas or network at import time; `render.js`'s canvas rasteriser is not used by the bundle because PNG output is done by `formularly-picture`.
* **DOM shim:** modules that expect browser globals at import time get a small shim adapted from `tests/js/dom-shim.mjs`: element creation, attributes, `dataset`, `classList`, `innerHTML` parsing, simple selectors, events with bubbling, `localStorage`, timers and `crypto.getRandomValues`. The bundle only needs the shim to survive module initialisation; the maths entry points are DOM-free.

### `FormularlyEngine` surface

| Function | Input | Output |
|---|---|---|
| `parseLatex(latex, optsJson)` | LaTeX source | `{doc, warnings, …}` JSON (the equation AST) |
| `toLatex(astJson, optsJson)` | AST JSON | canonical LaTeX string |
| `normalizeAst(astJson)` | AST JSON | normalised AST JSON |
| `renderSvg(astJson, optsJson)` | AST JSON, options | `{svg, width, height, baseline, …}` JSON |
| `layout(astJson, optsJson)` | AST JSON, options | layout box tree and metrics JSON |
| `ommlToAst(xml, optsJson)` | OMML XML | `{doc, ok, …}` JSON |
| `astToOmml(astJson, optsJson)` | AST JSON | `{xml, ok, …}` JSON |
| `evaluate(expr, optsJson)` | calculator source | evaluation result JSON |
| `chemistry(action, argsJson)` | function name and positional JSON arguments | result JSON |
| `linearText(astJson)` | AST JSON | plain-text linear form |
| `version` | — | `0.4.1.0` |

### `MathEngine` trait

`formularly_core::engine::MathEngine: Send + Sync` mirrors the surface above:

```rust
pub trait MathEngine: Send + Sync {
    fn parse_latex(&self, latex: &str) -> Result<Value>;
    fn to_latex(&self, ast: &Value) -> Result<String>;
    fn normalize_ast(&self, ast: &Value) -> Result<Value>;
    fn render_svg(&self, ast: &Value, opts: &Value) -> Result<Value>;
    fn layout(&self, ast: &Value, opts: &Value) -> Result<Value>;
    fn omml_to_ast(&self, omml: &str) -> Result<Value>;
    fn ast_to_omml(&self, ast: &Value, display: bool) -> Result<Value>;
    fn evaluate(&self, expr: &str) -> Result<Value>;
    fn chemistry(&self, action: &str, args: &Value) -> Result<Value>;
    fn linear_text(&self, ast: &Value) -> Result<String>;
    fn engine_version(&self) -> Result<String>;
}
```

`formularly-js` provides the implementation (`QuickJsEngine`): one `rquickjs::Context`/`Runtime` pair evaluates the bundle once and keeps it for the process lifetime; calls are serialised behind a mutex because a QuickJS runtime is single-threaded. Values cross as JSON strings. A JavaScript exception becomes `CoreError` with the exception text, so callers see the same parse and evaluation messages the browser shows.

Crates that only need maths results (ooxml, picture, server, mcp, cli) take `Arc<dyn MathEngine>`; tests use the real QuickJS engine for the `formularly-js` crate and small stub engines elsewhere, so `formularly-ooxml` and `formularly-picture` compile without QuickJS or a C compiler (for example for the Windows target).

### Adding a module to the engine

1. Put the module under `app/js/core/` (ES module, no Node built-ins).
2. Import what the native side needs in `native/crates/formularly-js/entry/engine_entry.js` and expose it on `FormularlyEngine` as a JSON-in/JSON-out function.
3. Run `node scripts/build_js_bundle.mjs` to rewrite `engine_bundle.js`.
4. Add a Rust test in `formularly-js` that calls the new function through `MathEngine`, and a Node test under `tests/js/` for the module itself.

## Equation model and file formats

### AST

The JSON AST is the single source of truth. Root nodes are `{version: 1, type: "math", style: "display"|"inline", children: [...]}`; nodes are `char`, `text`, `space`, `template` (fractions, roots, scripts, n-ary operators, fences, cases, accents, over/under, labelled arrows, boxes, strikes, chemistry wrappers, phantoms), `matrix`, `pile` and the chemistry structures (`chem-structure`, `orbital`, `lewis`). Cursor paths address nested slots and matrix cells. The full node reference is in [FILE-FORMAT.md](FILE-FORMAT.md).

### Canonical payload

An own equation is one JSON document — the `formularly-equation` payload — holding the AST, metadata (id, revision, timestamps, source), render measurements and four SHA-256 hashes (AST, semantic projection, format projection, payload). The canonical JSON serialisation, validation and reconciliation rules are unchanged from 0.3.0.0; the Rust implementation in `formularly-core`/`formularly-ooxml` reproduces them byte for byte.

### Carriers

* **OLE compound file** — `word/embeddings/eqe_<id>.bin` (`.pptx`: `ppt/embeddings/…`): CFB v3/v4 with the `Formularly Equation` stream holding the payload and a rendered preview; `CompObj` carries the ProgID and CLSID; `Ole`/`ObjInfo` carry the object metadata.
* **Picture** — `word/media/eqe_<id>.svg` and `.png` (and EMF/WMF for the OLE variant): outline SVG with the payload in `<metadata>`, deterministic PNG with `iTXt`/`tEXt` chunks, EMF/WMF with a Formularly comment record (baseline in 1/16 pt plus JSON). Any carrier alone recovers the equation (copy/paste between documents).
* **customXml store** — `customXml/item1.xml` + `itemProps1.xml`: the canonical equation record used for reconciliation; legacy 0.2 stores are read.
* **OOXML anchors** — Word: `w:object` with `v:shape`/`v:imagedata` and `o:OLEObject ProgID="Formularly.Equation"`; inline baseline through `w:rPr/w:position` (half-points, `-round(depth_pt × 2)`); display equations in centred tab-stopped paragraphs with `SEQ` fields and `REF` bookmarks; no `w:sdt` content control around own equations; package `compatibilityMode` 15. PowerPoint: `p:graphicFrame`/`p:oleObj` with `mc:AlternateContent` and `p:pic` fallback, `FEQ_ID`/`FEQ_REV` tags; numbered equations keep the label `(n)` rather than a bare number.
* **OpenDocument** — `.odt` packages with the equation as MathML `draw:object`/`math:math` plus the canonical payload in package metadata.

### Pictures

`formularly-picture` renders the SVG produced by the JavaScript renderer:

* **PNG** — parsed with `usvg`, rasterised with `resvg`/`tiny-skia` at a chosen DPI, encoded deterministically (fixed chunk order, fixed compression settings, no timestamps), with the payload and baseline in `iTXt`/`tEXt` chunks. The same input always produces the same bytes.
* **EMF/WMF** — vector records written from the layout boxes and glyph outlines (`usvg` paths), with the Formularly comment record and a Windows-compatible header; Word and PowerPoint draw these directly, sharp at any zoom and in print.
* **SVG** — the engine's outline SVG, with explicit viewBox, ARIA labels and the embedded payload.

### Legacy formats and conversion

* **OMML → own equation** (`formularly-ooxml`): structural parse of Word `m:oMath`/`m:oMathPara` and PowerPoint `a14:m` into the AST, keeping chemistry as `\ce{…}` (sub/superscripts and charges become chemistry notation, not plain maths), grouping `= …` after n-ary operators outside the operator body, and converting legacy documents automatically on open. `formularly convert to-own` runs it in batch.
* **Own equation → OMML** (`formularly convert to-word`): the optional Convert to Word equation command; validated `m:oMath` output, never the default.
* **MTEF/OLE equations from other editors** — foreign `Equation.DSMT4` objects are detected by the scanner; their MTEF streams (or the copy inside the WMF picture) are translated into Formularly ASTs where the documented format allows. Unsupported constructs are reported, never silently dropped.
* **Numbering, references and batch operations** — `renumber`, `format`, `fallbacks`, `reconcile`, `xref` and `batch` operate on packages directly: `SEQ`/`REF` fields, tab stops from section/table geometry, regenerated pictures from stored payloads, duplicate-id repair and cross-reference insertion.

## OLE and the Windows opening path

`formularly-ole` implements the compound-file container and the COM server:

* **Registration** — machine-wide by the standard MSI under `HKLM\Software\Classes` plus its `WOW6432Node` view, or per-user under `HKCU\Software\Classes` plus its `WOW6432Node` view by the script installer (`scripts\windows\install.ps1`; `-MachineWide` for `HKLM`): `Formularly.Equation` (default value, `CLSID`, `Insertable`, `DefaultIcon`, `Protocol\StdFileEditing` subkeys), `CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}` with `LocalServer32` (quoted `<path>\formularly.exe`; COM starts it with `/Embedding`), `ProgID`, `VersionIndependentProgID`, `InProcHandler32`, `&Open`/`&Edit` verbs and the `DataFormats\GetSet` entries **as subkeys with a default value** (Windows COM reads subkeys, not named values). `.eqe` and `formularly://` register under the same `Software\Classes` key. Registry writes and removals use the .NET `Microsoft.Win32.RegistryKey` API with exact value kinds and report the real error message. The standard MSI is built by `scripts/windows/build_installer.ps1` (the standard-library generator `scripts/windows/build_msi.py`; an optional `signtool.exe` hook in `sign_installer.ps1` signs the binaries and MSI when a certificate is configured) and adds Formularly to Installed apps. Its registry values use the formatted `[INSTALLDIR]` token and the shortcuts use the `INSTALLDIR` directory key so they follow the real install folder; its `Upgrade` table, `FindRelatedProducts` and early `RemoveExistingProducts` replace older versions while keeping local data, and a LaunchCondition with a version-check action stops same/older installations with plain messages. Its uninstall action removes the payload, shortcuts and registry values, then runs a deferred, impersonated DLL custom action (embedded in the Binary table with CustomActionData from an immediate type 51 property setter) after `RemoveFiles` in the execution script, which retries and verifies removal of the local data folders, removes their parent only when empty and reports failures in plain words. The machine-wide script install removes a legacy per-user registration; the script uninstaller handles the data folders (`-Silent`, `-KeepData`, `-RemoveData`/`-Purge`). `formularly doctor` checks an installation read-only.
* **Server** — started with `/Embedding`, it registers a class factory, creates the object, implements `IOleObject` (`SetClientSite`, `DoVerb`, `Close`, `GetExtent`, `Update`), `IDataObject` (`GetData`/`SetData` plus `DAdvise`/`DUnadvise`/`EnumDAdvise` advisory connections), `IViewObject2` (`Draw`, `Freeze`/`Unfreeze`, `SetAdvise`/`GetAdvise`, `GetExtent`), and `IPersistStorage` (the `Formularly Equation` stream, with save/dirty generation tracking and no-scribble semantics). Double-click runs the primary verb: the equation data reaches the running Formularly window (or starts it), the user edits, and closing writes the updated payload and EMF/WMF pictures into the container's storage and queues the standard `OnDataChange`/`OnViewChange`/`OnSave`/`OnClose` notifications on a worker thread so the object's apartment stays free.
* **Copy and paste** — `POST /api/clipboard/copy` renders the EMF (and WMF) picture for the equation or selection; on Windows the native clipboard bridge in `formularly-ole::win::clipboard` places an embedded `Formularly.Equation` object (`Embed Source`, object descriptor, `CF_ENHMETAFILE`, `CF_METAFILEPICT`, `Formularly Equation Data` and `LaTeX`) on the clipboard; no PNG and no plain text, which Word and PowerPoint would paste instead of the object. Other systems fall back to the browser clipboard (PNG image, HTML, LaTeX/plain text).
* **Opening service** — `formularly-server` serves `/api/open/request`, `/api/open/launch`, `/api/open/pending` and `/api/open/consume` with signed single-use `fq1` tokens (HMAC over the equation id, expiry and nonce; consumed once, checked for expiry), plus `/api/handoff/*` for the token-protected dispatch/SSE channel (`ping`, `events`, `activity`, `session`, `open`, `requests/<id>/document`, `requests/<id>/ack`). A single-instance lock file and a local endpoint make a second launch hand its request to the running instance. The opening mode (panel beside the document or a separate window) is a saved setting.
* **macOS and Linux** — the `.app` bundle declares the `.eqe` UTI and the `formularly://` URL scheme; the generated AppleScript/VBA hook (used because Word for Mac does not host third-party OLE servers) and the Linux `.desktop` handlers call the same local opening endpoints.

## HTTP server

`formularly-server` serves the application and its API on loopback by default:

| Route | Behaviour |
|---|---|
| `GET /api/health` and `GET /health` | JSON with version, engine version, tool count and uptime. |
| `GET /api/version` | Product version (`0.4.1.0`) and engine version. |
| `GET /api/tools/list` (and `/api/tools`), `POST /api/tools/call` | Tool schemas and the same 43-tool dispatch as MCP (`{"name", "arguments"}` → `{"ok", "result"}`). |
| `POST /api/export/docx`, `/api/export/pptx`, `/api/export/svg`, `/api/export/png` | Build documents and pictures from LaTeX/AST; own equations by default. |
| `/api/open/*` | Single-use opening tokens and pending opens. |
| `/api/handoff/*` | Token-protected local dispatch with SSE events, including `/api/handoff/activity` and `/api/handoff/events`; the browser app stops retrying when the channel is absent. |
| `GET /api/library…` | Revision library with ETags, leases and search. |
| `GET /api/presets`, `/presets/*` | EQP preset data. |
| `POST /api/collab/<room>/…`, SSE `/events` | Collaboration rooms (CRDT operations, presence, permissions). |
| `/api/ocr`, `/api/voice/transcribe`, `/api/tdl/translate` | Optional handwriting/OCR, voice and TDL endpoints. |
| `GET /`, `/app/*`, `/office/*`, `/data/*`, `/assets/*` | Static files from `app/`, `office/`, `data/` and the bundled assets. |

Static responses carry `ETag` (content hash), `Last-Modified` and `Cache-Control: no-cache`, and answer conditional requests with `304 Not Modified`; API responses are `Cache-Control: no-store`. The service worker cache name carries the product version (`formularly-v0.4.1.0`). Request bodies are size-limited; JSON parse errors answer `400` with a stable message; unknown `/api/*` paths answer `404` JSON.

* **TLS** — `--https` generates a local certificate with `rcgen` (stored in the per-user certificate folder, or supplied with `FORMULARLY_TLS_CERT`/`FORMULARLY_TLS_KEY`) and serves HTTPS for the Office add-ins; the same certificate is what `formularly office cert` and the doctor report on.
* **Single instance and ports** — `formularly serve` takes a lock file in the per-user data folder; a second invocation either hands over to the running instance or reports the occupied port. The port-in-use probe is a non-blocking connect with a short deadline, so an occupied port is reported immediately instead of hanging.

## MCP server

`formularly-mcp` implements JSON-RPC 2.0 and the Model Context Protocol:

* **Transports:** stdio with newline framing or `Content-Length` framing; HTTP `POST /mcp` (also `/` and `/rpc`), `GET /health`, `GET /tools`.
* **Methods:** `initialize` (negotiates protocol version), `notifications/initialized`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/read`, `prompts/list`, `prompts/get`; batches and notifications are handled, empty batches rejected.
* **Protocol versions:** `2025-06-18` (default), `2025-03-26`, `2024-11-05`, `2024-10-07`.
* **Tools:** 43 tools. The tool runtime (`tools.rs`) validates arguments, dispatches to the embedded JavaScript engine (`calculate`, symbolic and conversion tools, rendering) or to Rust implementations (chemistry, units, matrices, graph, handwriting, search), and returns the MCP envelope `{content: [{type: "text", text: <JSON>}, …], structuredContent: <result>, isError: <bool>}`.
* **Errors:** tool failures return `isError: true` with `error: {code, message}` inside `structuredContent` and an `ok: false` envelope; protocol failures return JSON-RPC errors (`-32700`, `-32600`, `-32601`, `-32602`, `-32603`).

The CLI exposes the same server as `formularly mcp --stdio`, `formularly mcp --http --port 8765`, `formularly mcp --list-tools` and `formularly mcp --call <tool> <json>`; `formularly serve --mcp-port 8765` serves HTTP MCP next to the app. [MCP.md](MCP.md) documents every tool.

## Command line

```
formularly [--version] [--help] <command> [options]
```

| Command | Purpose |
|---|---|
| `serve` | Run the web app + API server (`--host`, `--port`, `--https`, `--open`, `--no-browser`, `--mcp-port`, `--quiet`). |
| `export` | Write a document or picture from LaTeX or an input file: `--format docx|pptx|odt|svg|png|latex`, `--latex` (repeatable), `--input`, `--ast-file`, `--out`, `--title`, `--description`, `--numbered`, `--fontsize`, `--dpi`, `--color`, `--word-equations` (OMML instead of own objects), `--json`. Own equations by default. |
| `convert` | `convert to-own <file>` converts legacy OMML equations to Formularly equations; `convert to-word <file>` emits clean OMML for an own equation. |
| `inspect`, `validate`, `renumber`, `format`, `reconcile` | Document services over `.docx`/`.pptx`/`.odt` packages. |
| `mcp` | MCP server on stdio (default) or HTTP (`--stdio`, `--http`, `--host`, `--port`, `--list-tools`, `--call`, `--quiet`). |
| `open <file|link>` | Open an `.eqe` file, a document, or a `formularly://` link in the running window. |
| `office doctor|cert|sideload` | Check the Office add-in setup and certificate; create the local HTTPS certificate; install the add-in manifests. |
| `selftest` | Quick end-to-end self-test of the tool registry, solver, calculus, balancing, units, matrices, DOCX build and MCP initialisation. |
| `examples` | Write the sample documents (`--out`). |
| `install` | Print or perform the per-user install steps for the current system. |

## Security

* No `eval`/`new Function` in the expression parser; the calculator and chemistry parsers are hand-written in JavaScript and Rust.
* Input limits on HTTP, MCP and document intake: text 12,000 characters, JSON bodies bounded, archives guarded by entry count, uncompressed size, nesting depth and entity-free XML (the Rust port of the guard limits), path traversal rejected, quarantined packages reported.
* Opening and handoff tokens are HMAC-signed, single-use, expiring; the local server binds loopback by default and rejects cross-origin state changes without a token.
* Plugins are permission-sandboxed; URL plugins run in an isolate; no network access is used by any tool.
* TLS certificates are generated locally with `rcgen` and stored user-private (key file mode `0600`); no certificate is shipped.

## Versioning, build and release

* **Product version:** `0.4.1.0` in the footer, service worker cache name, Office manifests, `package.json`, `desktop/package.json`, LibreOffice description, installers, MCP server version and `formularly_core::PRODUCT_VERSION`. Cargo manifests declare `0.4.1` (semver) with the product version constant documenting the mapping. Data-file format versions are unchanged.
* **Build:** `node scripts/build_js_bundle.mjs` (only when `app/js/core` changes), then `cargo build --release`. The workspace uses `serde`, `serde_json`, `sha2`, `base64`, `getrandom`, `rquickjs` (QuickJS), `resvg`/`usvg`/`tiny-skia`, `zip`, `quick-xml`, `rcgen` with `rustls`/`rustls-pemfile` for the optional TLS feature, and the `windows` crate for the COM server; every dependency's licence is listed in `THIRD_PARTY_NOTICES.md`.
* **CI:** `.github/workflows/ci.yml` runs the environment, version and workflow checks, the Rust workspace tests and release build on Linux, Windows, macOS (Apple Silicon) and macOS (Intel), the JavaScript suite and the acceptance packs on Node 22 and Node 26 for the same platforms, and the example checks, add-in package checks and server smoke test. `.github/workflows/release.yml` verifies the tag against the product version, rebuilds and checks the packages, builds native release archives for each platform and attaches them (with checksums and a release manifest) to the GitHub release. Build outputs are not committed.
* **Packaging:** `packaging/linux` (`.desktop`, MIME XML, AppStream metadata, man page, icons, XDG install/uninstall, `.deb` and AppImage recipes), `packaging/macos` (`.command` launcher, `.app` bundle with `Info.plist` `CFBundleURLTypes`/UTI, codesign/notarize/staple helpers) and `packaging/windows`/`scripts/windows` (standard MSI generator, PowerShell script installer, .NET registry layer, COM probe, installation doctor and launcher shim).
