# formularly-js

Rust host for Formularly's JavaScript maths engine. The browser-side modules in
`app/js/core` (LaTeX parser, layout, SVG renderer, OMML conversion, equation
objects, calculator and chemistry) are bundled into `src/engine_bundle.js` and
evaluated in an embedded QuickJS runtime. Native services therefore run the
same maths code as the web app.

## Layout

| File | Purpose |
| --- | --- |
| `entry/engine_entry.js` | Bundle entry. Imports `app/js/core` modules and exposes `FormularlyEngine`. |
| `entry/polyfills.js` | `TextEncoder`, `TextDecoder`, `atob`, `btoa` and `console` for QuickJS. |
| `src/engine_bundle.js` | Generated single-file bundle (dependency-free Node bundler, IIFE with a module registry). |
| `src/lib.rs` | QuickJS host, typed API (`EngineExt`, `RenderedEquation`, `EquationObject`), render cache and engine pool. |
| `src/node.rs` | Node.js host (`NodeEngine`) using the same bundle. |
| `node/runner.mjs` | Line-delimited JSON runner used by `NodeEngine`. |
| `scripts/build_bundle.mjs` | Rebuilds the bundle or verifies that the checked-in bundle is current (`--check`). |
| `tests/engine_api.rs` | Integration tests for both hosts. |

## QuickJS host

```rust
use formularly_js::JsEngine;
use serde_json::json;

let engine = JsEngine::new()?;
let rendered = engine.render_equation(r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}", &json!({}))?;
println!("{} pt wide, baseline {}", rendered.width_pt(), rendered.baseline_16ths());
```

`JsEngine::new()` starts a worker thread that evaluates the bundle once, then
performs a version handshake against `formularly_core::PRODUCT_VERSION`; a
mismatch is an error.

### Typed API (`EngineExt`)

Available as inherent methods on `JsEngine` and `NodeEngine`:

- `health() -> EngineHealth` — engine version, product version, bundle SHA-256
  and size, runtime name and the list of entry methods.
- `render_equation(latex, opts) -> RenderedEquation` — parse, lay out and
  render in one call. The result carries the canonical LaTeX, normalised AST,
  SVG, em metrics, the render record in points (`width_pt`, `height_pt`,
  `depth_pt`, `dpi`, EMU/twip fields), the Word/PowerPoint anchor
  (`positionHalfpoints`, `baseline16ths`, `pictureHeightPt`, `vmlStyle`, ...)
  and the `ast`/`semantic`/`format` hashes.
- `render_latex`, `render_ast`, `render_batch(&[RenderRequest])` — batch calls
  preserve order and report per-item errors.
- `build_equation_object(input, opts) -> EquationObject` — accepts LaTeX or
  serialised AST; returns the canonical payload (`canonical`) and its parsed
  form. Supply `id` and `now` for deterministic output.
- `parse_equation_object`, `try_parse_equation_object`, `verify_equation_object`,
  `update_equation_object`, `duplicate_equation_object`, `embed_equation_in_svg`,
  `extract_equation_from_svg`, `extract_equation_from_text`,
  `equation_to_office_meta`, `describe_equation_object`.
- `canonical_json(value)`, `parse_latex_info(latex, opts)`, `plain_text(ast)`,
  `count_nodes(ast)`, `to_word_omml(input, opts)`.
- `invoke(method, args)` and `invoke_batch(&[InvokeRequest])` — raw access to
  every entry method.
- `engine_version()`.

`JsEngine` also provides:

- `render_cached(latex, opts)`, `cache_stats()`, `clear_cache()` — memoises
  rendered equations by LaTeX text and options.
- `JsEnginePool::new(n)` — fixed pool of engines; `render_equation` and
  `render_cached` pick the next engine in rotation.

Both hosts implement `formularly_core::engine::MathEngine` (`parse_latex`,
`to_latex`, `normalize_ast`, `render_svg`, `layout`, `omml_to_ast`,
`ast_to_omml`, `evaluate`, `chemistry`, `linear_text`, `engine_version`).

## Entry protocol

`FormularlyEngine.invoke(method, argsJson)` takes a JSON array of arguments and
returns JSON text:

```json
{"ok": true, "value": ...}
{"ok": false, "error": {"name": "...", "code": "...", "message": "..."}}
```

`FormularlyEngine.batch(requestsJson)` runs `[{method, args}, ...]` and returns
`{"ok": true, "value": [{"ok": true, "value": ...}, ...]}`. Errors carry the
JavaScript error name and machine-readable code (for example
`unsupported-format` from `EquationObjectError`, or `unknown-chemistry-action`).

The historical text methods (`parseLatex`, `renderSvg`, `toLatex`, ...) remain
available on `FormularlyEngine` for direct evaluation of the bundle in Node.js.

## Node.js host

`NodeEngine::new()` starts `node --input-type=module -e <runner>` with
`FORMULARLY_ENGINE_BUNDLE` pointing at `src/engine_bundle.js` and talks
newline-delimited JSON over stdin/stdout. The runner refuses to start when the
file's SHA-256 differs from the embedded bundle. Node is located through
`FORMULARLY_NODE`, then `PATH`, then `~/.local/node/bin/node`. The QuickJS
runtime is the shipped host; `NodeEngine` is intended for parity checks and
diagnostics.

## Bundle source

`entry/engine_entry.js` imports the modules from `app/js/core` and installs
`entry/polyfills.js` first. QuickJS has no web APIs, so the polyfills provide
UTF-8 `TextEncoder`/`TextDecoder`, base64 `atob`/`btoa` and a no-op `console`
before any module is evaluated.

Rebuild or verify the bundle:

```sh
node native/crates/formularly-js/scripts/build_bundle.mjs
node native/crates/formularly-js/scripts/build_bundle.mjs --check
```

`--check` rebuilds in memory and exits non-zero when the bytes differ from
`src/engine_bundle.js`. The bundler is a dependency-free Node script
(`scripts/build_js_bundle.mjs`), so no npm packages are needed. The build is
deterministic: the same sources produce the same bytes and SHA-256.

## Tests

```sh
cargo test -p formularly-js
node --test tests/js/engine-host.test.mjs
```

The Rust tests cover the version handshake, golden metrics and anchor values for
the quadratic formula, inline/display styling, integrals, sums, label arrows,
chemistry, matrices and `\mathrm{det}(A)`, determinism across engines and
hosts, canonical equation objects and hashes, update/duplicate/embed flows,
structured errors, batch calls, the render cache and concurrent pool use. The
Node test checks that the checked-in bundle matches the current `app/js/core`
modules.
