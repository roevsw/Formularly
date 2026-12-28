# Testing & verification

Run every command from the repository root. Two tools build and test the project: **Rust** (stable, edition 2021; 0.4.1.0 was built and tested on Linux with 1.93.1 and on Windows with 1.100.1 (MSVC); 0.4.0.1 was built and tested on Windows with 1.100.1 (MSVC)) and **Node.js 20+** (22.14.0 for the 0.4.1.0 Linux numbers and 26.15.1 for the 0.4.1.0 Windows numbers; 26.15.1 for 0.4.0.1; 22.14.0 for 0.4.0.0). Node is needed for the JavaScript engine tests, the acceptance packs and rebuilding the embedded engine bundle — never to run the application. Python is not required to run any suite of the shipped application; the Python package under `equation_editor/` and the Python helpers under `tests/` and `scripts/` remain development-only parity and packaging checks, listed at the end with the reason they stay.

On Windows use `node` and `cargo` the same way (in PowerShell or cmd); write the JavaScript test command with an explicit file list if the shell does not expand `tests/js/*.test.mjs`.

## Native workspace (Rust)

| Command | What it covers |
|---|---|
| `cargo test --workspace` | Every crate's unit and integration tests. |
| `cargo test -p formularly-core` | `PRODUCT_VERSION`/`VERSION`, error mapping, payload canonicalisation and hashes, opening tokens (`fq1` mint/verify/inspect, links, locks, settings). |
| `cargo test -p formularly-js` | The bundle evaluated in QuickJS: LaTeX parse and serialise, AST normalisation, layout metrics, SVG render, OMML↔AST, calculator evaluation, chemistry calls, linear text, version and error mapping. |
| `cargo test -p formularly-picture` | Outline SVG → PNG determinism, PNG `iTXt`/`tEXt` payload and baseline metadata, EMF/WMF headers and Formularly comment record, picture inspection and extraction. |
| `cargo test -p formularly-ooxml` | OPC/ZIP plumbing, DOCX/PPTX/ODT writers and readers, own-equation anchors (`w:object`/`p:graphicFrame`), baseline and centring geometry, `SEQ`/`REF` numbering, legacy OMML scan/convert with chemistry preserved, renumber/format/reconcile/fallbacks, semantic AST merge, archive/XML guard limits, streaming patcher and metrics. |
| `cargo test -p formularly-ole` | CFB v3/v4 reader and writer, `Formularly.Equation` streams (`CompObj`, `Ole`, `ObjInfo`, `Formularly Equation`, `Formularly Preview`, `Formularly Preview WMF`), embedding parts and anchors, advisory-connection bookkeeping (`DAdvise`/`DUnadvise`, `IViewObject2`, save/dirty generation, `SendMedium`), plus Windows-target compilation of the COM server and clipboard bridge. |
| `cargo test -p formularly-server` | Routing, static files with `ETag`/`Last-Modified`/`304` and `no-cache`, `no-store` API responses, `/api/health`, export endpoints, `/api/tools/*`, `/api/open/*` and `/api/handoff/*` single-use tokens and SSE, TLS leaf generation, single-instance lock and the fast port-in-use probe. |
| `cargo test -p formularly-mcp` | JSON-RPC 2.0 framing (newline and `Content-Length`), `initialize` and protocol negotiation, `tools/list` (43 tools), `tools/call` envelopes, `resources/*`, `prompts/*`, batches/notifications, error codes and the HTTP transport. |
| `cargo test -p formularly-cli` | `formularly` subcommands and flags, exit codes, output files, `selftest`, `export` (including PowerPoint pagination/scaling), `convert`, `inspect`/`validate`/`renumber`/`format`, `mcp --list-tools`/`--call`, `office`, `doctor`, `examples`, OLE edit sessions and clipboard endpoint. |
| `cargo test -p formularly-cli --test desktop_focus` | `/api/desktop/focus` and `/api/desktop/status`: relay to the desktop shell, direct `open-new` control requests to the native window host (tool size, title, minimum size, URL), validation, refusal and unavailable-host answers. |
| `cargo test -p formularly-window-ipc -p formularly-window` | Window host record and control channel, launch arguments, bridge message parsing, local address rules, file encodings, response escaping and the native window error path. |
| `cargo test -p formularly-desktop` | Argument parsing, single-instance handover, `formularly://` and `.eqe` dispatch, native window and explicit browser launching, focus-window options, native window-host requests (one `open-new` control request per tool with its size, title and minimum size, never a browser process) and focus forwarding over the single-instance channel. |
| `cargo test -p formularly-uninstall-ca` | Uninstall data cleanup: CustomActionData parsing, data folder safety checks, keep/remove answers, retries, verification, parent-only-if-empty removal, plain failure text and linked-folder refusals. |
| `cargo build --release --workspace` | Builds the release binary `target/release/formularly` (`formularly.exe` on Windows). |
| `bash scripts/windows/check-target.sh x86_64-pc-windows-msvc` (or `x86_64-pc-windows-gnu`) | Compiles the whole native workspace and every test target for a Windows target from a Unix host. The target's Rust standard library must be installed; the GNU target also needs the MinGW-w64 C compiler `x86_64-w64-mingw32-gcc` for the bundled C code. The script checks the prerequisites and prints the exact `cargo check` command; on Windows, `cargo check --workspace --all-targets` checks the native target. |

The QuickJS host uses `rquickjs` 0.9, which ships ready-made bindings for x86_64 on Windows, Linux and macOS and for aarch64 on Linux and macOS. Those targets build `formularly-js` with a C compiler only; other targets generate the bindings with `bindgen` and also need `libclang` headers (point `BINDGEN_EXTRA_CLANG_ARGS` at their include directory when they live in a non-default place). The other crates do not need a C compiler, and Node is needed only for the bundle and the JavaScript suites.

## Embedded JavaScript engine and acceptance packs

| Command | What it covers |
|---|---|
| `node scripts/build_js_bundle.mjs` | Rebuilds `native/crates/formularly-js/src/engine_bundle.js` from `app/js/core` through the entry point with a dependency-free bundler (no npm packages). |
| `node scripts/build_js_bundle.mjs --check` | Verifies the checked-in bundle is current (`engine bundle is up to date`, exit 0); exits 1 when `app/js/core` changed. |
| `node --test tests/js/*.test.mjs` | The full JavaScript engine suite: calculator engine and CAS, keypad/panel, natural display and 2D entry, chemistry/SMILES/balance, periodic table, solver and steps, layout/render/formatting, presentation, shortcuts, voice/NLP/units, TDL, plugins, collaboration, graph, handwriting, accessibility, drag/clipboard, the equation object session and the focus-window bridge (`desktop-bridge.test.mjs`: tool/label/size parity with the native table, native window-host `openWindow` requests, desktop shell request, pop-up fallback, validation). |
| `node tests/acceptance/run.mjs` | Calculator acceptance pack on Node alone: harness self-tests, fixture validation, the engine adapter and the smoke example. |
| `node tests/acceptance/run.mjs --validate` | Fixture validation only (407 cases, 17 properties, 9 benchmarks, 14 acceptance checks). |
| `node tests/acceptance/run.mjs --no-self-tests --json report.json` | Engine run only, with a machine-readable report. |
| `node tests/acceptance/bin/run-acceptance.mjs --adapter tests/acceptance/js/formularly-adapter.mjs` | The conformance runner against the real calculator engine: 407 cases, 17 properties, 9 benchmarks. |
| `node --test tests/acceptance/js/test/*.test.mjs` | Acceptance harness self-tests (74 tests in the Node runner). |
| `node tests/chemistry_acceptance/scripts/run_acceptance.mjs --strict` | Chemistry acceptance on Node alone: JavaScript unit suite (221 tests) plus the conformance matrix against the application modules; pending capabilities fail with `--strict`. |
| `node tests/chemistry_acceptance/scripts/report.mjs` | JavaScript chemistry conformance cases only (175 cases, 0 pending). |
| `node --test tests/chemistry_acceptance/tests/js/*.test.mjs` | Chemistry pack JavaScript unit suites (oracle, invariants, parity, conformance, harness, adapters, runner). |
| `node scripts/ci/run_acceptance.mjs` | Both packs through their Node entry points with their harness self-tests (what CI runs). |

## Application checks

| Command | What it covers |
|---|---|
| `formularly selftest` | End-to-end smoke of the built binary: tool registry, solve, differentiate, integrate, balance, units, check, matrix determinant, DOCX build and MCP `initialize`. |
| `formularly --version` | Prints `Formularly 0.4.0.1`. |
| `formularly mcp --list-tools` | Prints the 43 tool schemas as JSON. |
| `formularly mcp --call solve_equation '{"equation":"x^2-5x+6=0"}'` | Runs one tool through the MCP tool runtime and prints the JSON result. |
| `formularly serve --port 8000 --no-browser`, then `curl http://127.0.0.1:8000/api/health` | Server smoke: health JSON with version and tool count, static app files, cache headers. |
| `python3 -m unittest tests.test_desktop_focus_windows` | Real `formularly serve` and `formularly-desktop` with a stand-in native window host: detach requests send `open-new` control requests with the tool's URL, size, title and minimum size (never a browser window), a second launch forwards its focus request to the running shell, the command-line service asks the window host directly, and a standalone service reports `desktop: false` with `503 desktop_unavailable`. |
| `node scripts/ci/smoke_server.mjs --bin target/release/formularly` | Automated server smoke test: starts the binary, fetches health, static files, export endpoints and tool calls, then shuts it down. |
| `formularly office doctor` | Office readiness: add-in manifests, task panes, served URLs, health, export endpoints and certificate checks. |
| `formularly doctor [--install-dir DIR] [--scope auto|machine|user] [--snapshot FILE] [--plan FILE] [--check-ole FILE] [--json]` | Read-only Windows installation check: installed files, `Formularly.Equation` registration in both registry views, shortcuts, Programs and Features entry and local data folders; synthetic snapshots work on any system. |
| `formularly export --format docx --latex 'x^2' --out /tmp/x.docx` then `formularly validate /tmp/x.docx` | Export produces a valid package with a Formularly own equation. |
| `formularly convert legacy.docx` / `formularly convert to-word doc.docx` | Legacy OMML, legacy picture anchors and `Equation.DSMT4` objects of other editors become Formularly own equations; `to-word` is the explicit Word-equation path (optionally `--id ID`). |
| `formularly update doc.docx --id ID --latex 'x^2+1=0' --out updated.docx` | Edit one own equation in place: same identifier, revision + 1, new payload in the object and store, redrawn EMF picture. The HTTP endpoint `POST /api/equation/update` does the same with base64 document bytes. |
| `formularly format doc.docx --size 18 --color '#ff0000' --out formatted.docx` | Restyle every own equation (font size, colour, `--regenerate` to redraw) keeping identifiers, numbering and geometry. |
| `formularly renumber doc.docx --out renumbered.docx` | Renumber display equations in document order (Word `SEQ` fields and bookmarks; PowerPoint number boxes), skipping inline equations. |
| `formularly reconcile doc.docx [--prune]` | Compare the customXml equation store with the live objects and pictures, repair missing or outdated records and report orphans. |
| `formularly to-word-equations doc.docx --id eq_… --out word.docx` | Convert one own equation back to a Word equation, leaving the others as own objects. |

## Repository and release checks

| Command | What it covers |
|---|---|
| `node scripts/ci/check_version.mjs --expect 0.4.0.1` | Product version sites across manifests, footer, service worker, installers and MCP server (61 locations). |
| `node scripts/ci/check_environment.mjs` | Plain-environment check (paths, encodings, tool versions). |
| `node scripts/ci/check_workflows.mjs` | Validates `.github/workflows/ci.yml` and `release.yml` (jobs, steps, commands, matrix entries, version checks). |
| `node scripts/ci/run_js_tests.mjs` | Runs the JavaScript suites and reports the exact totals. |
| `node scripts/ci/check_examples.mjs` | Validates the sample documents under `examples/` (own equations present, packages valid). |
| `node scripts/build_dist.mjs` and `node scripts/ci/check_dist.mjs` | Rebuild and check the add-in packages under `dist/`. |
| `node scripts/ci/package_source.mjs --out build/ci` | Builds the source archive. |
| `node scripts/ci/package_native.mjs --platform linux --arch x64 --out dist/native` | Builds a native release archive for a platform (`linux`/`win`/`mac`, `x64`/`arm64`). |
| `node scripts/ci/release_manifest.mjs --dir dist/native --out dist/native --all-desktop --max-desktop-mb 50` | Checksums, release manifest and size check. |
| `node scripts/check_docs.mjs` | Documentation consistency: local links and images, repository paths named in code, product version mentions and `formularly` command lines against the native sources. |
| `python3 -m unittest tests.test_linux_packaging tests.test_icon_pipeline tests.test_release_signing tests.test_release_packaging_audit tests.test_office_tooling tests.test_version_consistency tests.test_macos_packaging -q` | Development checks for packaging, icons, signing scripts, Office tooling, version sites and the macOS bundle scripts (syntax/plist checks; macOS steps are not verified on macOS). |
| `python3 -m unittest discover -s scripts/windows/tests -p 'test_*.py' -q` | Development checks for the Windows installer scripts and their helpers (PowerShell availability gates the dry runs; the Windows-specific checks are run on Windows 11). |
| `pwsh -NoProfile -File scripts/windows/check-scripts.ps1` | Windows PowerShell 5.1 compatibility and static-safety check for every script under `scripts/` (syntax, commands, .NET APIs, encoding, headers, catch error handling and safe removal targets). |
| `pwsh -NoProfile -File scripts/windows/check-word.ps1 -Document file.docx [-ControlDocument control.docx] [-Json]` | Windows-only Word probe for `OLEFormat.ProgID`/`ClassType` and Protected View state (not exercised on Linux). |
| `FORMULARLY_SOURCE=$PWD python3 -m pytest -q scripts/windows/tests` | PowerShell and MSI package tests: plan/dry-run/snapshot, uninstaller safety, .NET registry layer, MSI structure and determinism, data/legacy policy, 5.1 compatibility checker, installation doctor and cross-target script. |
| `python3 scripts/run_object_suites.py` | Development parity suites under `tests/suites/`, each package collected in its own pytest process. |
| `python3 scripts/ci/run_e2e.py` | Runs every browser end-to-end script under `tests/e2e/` in a fixed order against the native `formularly serve` binary (headless Chromium; `--server python` selects the development server as a fallback). |
| `python3 tests/chemistry_acceptance/scripts/run_acceptance.py --strict` | Development parity harness: the 165 Python conformance cases and the 175 JavaScript cases, plus both unit suites. |

## Measured results

### 0.4.1.0 with the macOS fixes of 28 December 2026 — measured on Windows 11

Rust 1.100.1 (MSVC), Node.js 26.15.1, Python 3.12, against the release binaries built on Windows from these changes, with Formularly closed. The macOS-only code is not compiled on Windows; the macOS runners on GitHub build and test it.

| Check | Command | Result |
|---|---|---|
| JavaScript | `node --test tests/js/*.test.mjs` | 1,990 tests, 1,987 passed, 0 failed, 3 skipped |
| Python | `python -m unittest discover -s tests -p 'test_*.py'` | 1,452 tests, 1,450 passed, 147 skipped; the two PowerShell checks in `test_office_tooling` fail where Windows blocks scripts (its default) and pass when scripts are allowed for the run |
| Object suites | `python scripts/run_object_suites.py` | 1,402 passed, 0 failed, 35 skipped |
| Rust | `cargo test --workspace --no-fail-fast` | 1,125 passed, 0 failed, 1 ignored |
| Windows package and scripts | `python -m pytest scripts/windows/tests -q` (scripts allowed for the run, Rust on the path) | 163 passed, 7 skipped, 2 failed: `check-target.sh` gets the Rust library folder as a Windows path with backslashes and does not find the library in it |
| Browser end-to-end | `python scripts/ci/run_e2e.py` list (native server) | 26 of 26 scripts pass |
| Word/PowerPoint fixtures | `node tests/fixtures/word-powerpoint/validate.mjs` | 1,810 checks pass |
| Acceptance | `node scripts/ci/run_acceptance.mjs` and `python tests/chemistry_acceptance/scripts/run_acceptance.py --strict` | pass |
| Native server smoke | `node scripts/ci/smoke_server.mjs --bin target/release/formularly` | 32 checks |
| Version sites | `node scripts/ci/check_version.mjs --expect 0.4.1.0` | 61 locations match |
| Engine bundle, docs, dist, examples, workflows, source archive, PowerShell scripts | `build_js_bundle.mjs --check`, `check_docs.mjs`, `build_dist.mjs` + `check_dist.mjs`, `check_examples.mjs`, `check_workflows.mjs`, `package_source.mjs`, `check-scripts.ps1` | pass |
| Real program | the built window, an equation with unsaved changes, the close button | the window and Formularly closed without asking about the unsaved changes |

### Revision 0.4.1.0 — measured on Windows 11

Rust 1.100.1 (MSVC), Node.js 26.15.1, Python 3.12, against the release binaries built on Windows, with Formularly closed; the MSI was built from them and installed.

| Check | Command | Result |
|---|---|---|
| JavaScript | `node --test tests/js/*.test.mjs` | 1,980 tests, 1,977 passed, 0 failed, 3 skipped |
| Python | `python -m unittest discover -s tests -p 'test_*.py'` | 1,450 tests, OK (148 skipped) |
| Object suites | `python scripts/run_object_suites.py` | 1,402 passed, 0 failed, 35 skipped |
| Rust | `cargo test --workspace --no-fail-fast` | 1,122 passed, 0 failed, 1 ignored |
| Windows package and scripts | `python -m pytest scripts/windows/tests -q` | 161 passed, 11 skipped |
| Browser end-to-end | `python scripts/ci/run_e2e.py` (native server) | 26 of 26 scripts pass |
| Word/PowerPoint fixtures | `node tests/fixtures/word-powerpoint/validate.mjs` and its tests | 1,810 checks, 5 tests pass |
| Acceptance | `node scripts/ci/run_acceptance.mjs` | calculator and chemistry acceptance pass |
| Native server smoke | `node scripts/ci/smoke_server.mjs --bin target/release/formularly.exe` | 32 checks |
| Version sites | `node scripts/ci/check_version.mjs --expect 0.4.1.0` | every location matches |
| Docs, dist, examples, workflows, licences, bundle, theme, accessibility, icons, OOXML, packaging | the release checks listed above | pass |
| Real programs | MSI installed over 0.4.0.1 with Formularly running; Word and PowerPoint opened from File Explorer | double-click editing, repeated Update, inline size kept after Update, Copy → paste into Word as an editable equation |

### Revision 0.4.1.0 — measured on Linux x86_64

Rust 1.93.1, Node.js 22.14.0, Python 3.12.14, in the working tree, before the
Windows check above; no Windows, macOS or Office host was available there.

| Suite | Command | Result |
|---|---|---|
| JavaScript | `node --test tests/js/*.test.mjs` | 1979 tests, 1977 pass, 2 skipped, 0 fail (new: `equation-preferences-layout`, `template-replace`, `nudge-parts`, `editor-tab-order`, `document-title`, `insert-symbol-dialog`, `zoom-and-plugin-notice`) |
| Rust workspace | `cargo test --workspace --no-fail-fast` | 1129 passed, 0 failed, 1 ignored (78 test binaries) |
| Python development suite | `python3 -m unittest discover -s tests -p 'test_*.py'` | 1482 tests, 1458 pass, 24 skipped, 0 failures (development-only Python checks, run after fixing five packaging/own-page helper failures) |
| Release binary | `target/release/formularly --version` | `Formularly 0.4.1.0` |
| Engine bundle | `node scripts/build_js_bundle.mjs --check` | current, 56 modules |
| Version sites | `node scripts/ci/check_version.mjs --expect 0.4.1.0` | 61 locations match |
| Documentation | `node scripts/check_docs.mjs` | `OK: documentation matches the repository` |
| Interface language | `node scripts/interface_language_audit.mjs` | passes; English only |
| Dist packages | `node scripts/build_dist.mjs`, `node scripts/ci/check_dist.mjs` | 4 packages rebuilt for 0.4.1.0, validated |
| Examples | `node scripts/build_examples.mjs`, `node scripts/ci/check_examples.mjs` | 6 example files rebuilt with the 0.4.1.0 engine, validated |
| Object suites | `python3 scripts/run_object_suites.py` | 1403 passed, 0 failed, 34 skipped across 13 packages |
| Acceptance and chemistry | `node scripts/ci/run_acceptance.mjs`; `python3 tests/chemistry_acceptance/scripts/run_acceptance.py --strict` | 177/177 calculator checks; chemistry 165 Python + 175 JavaScript, PASS |
| Server smoke | `FORMULARLY_BIN=target/release/formularly node scripts/ci/smoke_server.mjs` | 32 checks passed |
| Linux packages | `packaging/linux/build_deb.sh --version 0.4.1.0 ...`; `build_appimage.sh --version 0.4.1.0 ...` | `formularly_0.4.1.0_amd64.deb` 10,858,040 bytes, SHA-256 `43db8e545db37f73bdacd510a261146a18cd4c60b501505d1bf2dd58aec378f1`; `Formularly-0.4.1.0-x86_64.AppImage` 15,006,200 bytes, SHA-256 `d2eef4467f338c0d9f5cd0bbbcfeeae9e3c26ff0347c9239d7501cd931d1ac2c` |

The layout factory values were compared directly with the 0.4.0.1 layout engine
on the same font metrics for x², x_{i_j}, a fraction, a matrix, a root index,
scripts, a sum, beside and above/below limits, display and inline integrals,
arrows, braces, accents, boxes, strikes, fences and the quadratic formula: the
dimensions agree to 1e-6.

Windows 11 (build 26300, x64), Rust 1.100.1 (MSVC), Node 26.15.1, Python 3.12.10, PowerShell 5.1, against the
0.4.0.1 release build. Every suite ran with Formularly closed, and the temporary folder, Formularly's own data
folder and `HKCU\Software\Classes` were compared before and after the run (Formularly's data and the temporary
folder were unchanged; the only registry keys added during the run were written by an unrelated Microsoft Store
app update).

| Suite | Command | Result |
|---|---|---|
| Self-test | `formularly selftest` (console companion) | ok |
| JavaScript engine | `node --test tests/js/*.test.mjs` | 1,899 tests, 1,896 passed, 0 failed, 3 skipped |
| Calculator acceptance | `node scripts/ci/run_acceptance.mjs` | `OK: calculator acceptance passed` |
| Chemistry acceptance | `python tests/chemistry_acceptance/scripts/run_acceptance.py --strict` | conformance 175/175 JavaScript, 165/165 Python, 177/177 distinct cases, 0 pending — `RESULT: PASS` |
| Python parity harness | `python -m unittest discover -s tests` | 1,442 run, OK, 148 skipped by their own Windows gates |
| Object/packaging pytest suites | `python scripts/run_object_suites.py` | 1,402 passed, 0 failed, 35 skipped across 13 suites |
| Windows package and script tests | `python -m pytest -q scripts/windows/tests` | 161 passed, 11 skipped, 5 subtests passed |
| PowerShell 5.1 checker | `scripts/windows/check-scripts.ps1` | 15 scripts checked, 0 problems |
| `check-ole` self-test | `scripts/windows/check-ole.ps1 -SelfTest` | exit 0 |
| Word/PowerPoint fixtures | `node tests/fixtures/word-powerpoint/validate.mjs`; `node --test tests/fixtures/word-powerpoint/fixtures.test.mjs` | PASS: 1,810 checks, 0 failed; fixtures tests 5/5 |
| Native server smoke | `node scripts/ci/smoke_server.mjs --bin target/release/formularly.exe` | 32 checks passed |
| Browser end-to-end (native server) | `FORMULARLY_E2E_SERVER=native python scripts/ci/run_e2e.py` | 25 browser scripts passed |
| Rust workspace | `cargo test --release --workspace` | 1,115 passed, 0 failed, 1 ignored; `formularly-cli` 145 passed again after the last change |
| Version and packaging | `node scripts/ci/check_version.mjs --expect 0.4.0.1`; `python scripts/audit_packaging.py --repo` | 61 version locations match 0.4.0.1; `Result: PASS` |
| Release checks | `check_dist`, `check_examples`, `check_workflows`, `check_environment`, `check_licences`, `build_js_bundle --check`, `theme_audit`, `a11y_audit --no-browser`, `check_icons`, `ooxml_audit --selftest`, `check_docs` | all exit 0 (`check_icons` needs its optional packages, from `requirements-dev.txt`) |

Real programs, not automated: the MSI installed, upgraded with Formularly running and uninstalled with both answers
to the data question; Word started from File Explorer for double-click opening, repeated Update and copy and
paste of Formularly equations; the installed window, its menu bar and the detached editor, calculator and
periodic-table windows used by hand.

### 0.4.0.0 on Linux (history)

The 0.4.0.0 delivery, measured on Linux x86_64, Rust 1.93.1, Node 22.14.0, PowerShell 7.4.6, Python 3.12.14, against the 0.4.0.0 release binary. Node 26 was not available for this revision. No Windows or macOS host was available; those results are marked not verified in [LIMITATIONS.md](LIMITATIONS.md).

| Suite | Command | Result |
|---|---|---|
| JavaScript engine | `node --test tests/js/*.test.mjs` | 1,854 tests, 1,852 passed, 0 failed, 2 skipped (137 test files; the skips are the optional sample folder of other editors' documents and TDL translator directory) |
| Calculator acceptance | `node scripts/ci/run_acceptance.mjs` (runs `node tests/acceptance/run.mjs`) | self-tests 74/74; fixtures 407 cases, 17 properties, 9 benchmarks, 14 checks, 0 errors; adapter 407/407 cases, 17/17 properties, 9/9 benchmarks — 433/433 passed, 0 failed, 0 skipped; smoke 18/18 — `OK: calculator acceptance passed` |
| Chemistry acceptance | `python3 tests/chemistry_acceptance/scripts/run_acceptance.py --strict` | JavaScript unit suite 221/221; conformance 175/175 JavaScript, 165/165 Python, 177/177 distinct cases, 0 pending — `RESULT: PASS` |
| Engine bundle | `node scripts/build_js_bundle.mjs --check` | up to date, 55 modules, 2,476,215 bytes, engine 0.4.0.0, exit 0 |
| Rust workspace | `cargo test --workspace --no-fail-fast` | 1,112 passed, 0 failed, 1 ignored (a doc-test snippet in `formularly-ole`), across 66 test binaries and 12 doc-test targets (78 result targets, 12 crates) |
| Python parity harness | `python3 -m unittest discover -s tests -p 'test_*.py'` | 1,473 run in 222.7 s, OK, 24 skipped by their own gates (optional signing tools, shellcheck, TDL directory and host-specific checks; each skip names its reason) |
| Object/packaging pytest suites | `python3 scripts/run_object_suites.py` | 1,403 passed, 0 failed, 34 skipped across 13 suites |
| Windows package and script tests | `FORMULARLY_SOURCE=$PWD python3 -m pytest -q scripts/windows/tests` | 168 passed, 3 skipped, 5 subtests passed (opt-in Windows signing test, root-only permission case and a Windows-only check) |
| `check_icons.py` | `python3 scripts/check_icons.py` | 121 passed, 0 failed (121 checks) |
| Theme and accessibility audits | `python3 scripts/theme_audit.py`; `python3 scripts/a11y_audit.py --no-browser` | 4 themes, 196/196 token pairings and 18 files, 256/256 stylesheet pairings pass; 10 HTML files, 0 errors, 0 warnings |
| OOXML audit self-test | `python3 scripts/ooxml_audit.py --selftest` | `ok`, exit 0 |
| Packaging audit | `python3 scripts/audit_packaging.py --repo` | 200 checks, 160 passed, 0 failed, 28 warnings, 12 skipped, `Result: PASS` |
| PowerShell 5.1 checker | `pwsh -NoProfile -File scripts/windows/check-scripts.ps1` | 15 scripts checked, 0 problems |
| `check-ole` self-test | `pwsh -NoProfile -File scripts/windows/check-ole.ps1 -SelfTest` | exit 0, selected [300, 400, 800]; empty command line cases selected [810, 820, 860] by registered executable path or parent process |
| Native server smoke | `node scripts/ci/smoke_server.mjs --bin target/release/formularly` | 32 checks passed |
| Word/PowerPoint fixtures | `node tests/fixtures/word-powerpoint/validate.mjs`; `node --test tests/fixtures/word-powerpoint/fixtures.test.mjs` | PASS: 1,810 checks, 0 failed; fixtures tests 5/5 |
| Browser end-to-end (native server) | `FORMULARLY_E2E_SERVER=native FORMULARLY_BIN=target/release/formularly python3 scripts/ci/run_e2e.py` | 25 browser scripts passed (24 `test_*.py` scripts plus `office_taskpane_preview.py`), headless Chromium against the 0.4.0.0 native server, including the start-up, toolbar (11 template menus / 236 variants, 10 symbol menus / 330 symbols, 9 tabs), multi-line, text-input, layout-formatting, focus-window, menu-bar (199 checks plus the full command suite), office mock-host (50 checks), handoff, shortcuts, plugin-sandbox, voice-fallback and workspace tab/search scripts; exit 0 |
| Native window X11 check | `python3 tests/e2e/native_window_check.py --repo . --binary-dir target/release` (with `--sysroot` when WebKitGTK 4.1 is not installed system-wide), driving `formularly-window`, `formularly-desktop` and `formularly serve --app-window` under Xvfb | 36/36 checks passed: real X11 toplevel 1100×720, page load, bridge `version: 0.4.0.0`, control ping/open/open-new, JavaScript bridge window, resize 1180×760, exit 0, desktop window 1560×1000 with local service, single-instance file/URL forwarding, no browser invoked, `serve --app-window`, `formularly open` window mode and panel reuse, closing window stops service, explicit missing-host error with no browser fallback |
| Version and documentation checks | `node scripts/ci/check_version.mjs --expect 0.4.0.0`; `node scripts/check_docs.mjs`; `python3 -m unittest tests.test_docs_hygiene` | 61 version locations match 0.4.0.0; documentation check `OK` (6 documents, 29 links + 15 anchors, 146 paths, 144 commands, 54 version sites, 24 facts; 8 warnings about development helpers); docs hygiene 6 tests OK |
| Licences, distributions, examples, workflows | `node scripts/check_licences.mjs`; `node scripts/ci/check_dist.mjs`; `node scripts/ci/check_examples.mjs`; `node scripts/ci/check_workflows.mjs` | 398 third-party crates, 0 missing, 0 stale, 0 unlisted npm packages; 4 dist packages validated (27/27/36/5 files, 101,813 / 102,032 / 118,747 / 6,919 bytes); 6 example files validated; 2 workflows, 9 jobs, 54 steps, 32 run commands validated |
| Linux packages | `packaging/linux/build_deb.sh --version 0.4.0.0 --arch amd64 --binary target/release/formularly --output-dir build/linux`, `packaging/linux/build_appimage.sh --version 0.4.0.0 --arch x86_64 --binary target/release/formularly --output-dir build/linux` | `formularly_0.4.0.0_amd64.deb` 10,139,908 bytes (SHA-256 `6c7f8468fe2d663e5d2803ee90b937fce644fd7da06c066d7c949774098f187d`); `Formularly-0.4.0.0-x86_64.AppImage` 14,936,568 bytes (SHA-256 `d65f4948cc7b1a707adff23d93d275a2a0cb9a5b6282a609f94c2b3311ed57e4`); extracted binaries report 0.4.0.0 and `selftest` 19/19 |
| Delivery archive | `node scripts/build_delivery.mjs --out build/delivery/formularly-v0.4.0.0.zip` then `node scripts/verify_delivery.mjs --archive build/delivery/formularly-v0.4.0.0.zip --python-tests --object-suites` | Clean extraction passes all 20 stages (10 archive checks and 10 run stages: self-test, Node, maths, chemistry, Rust, packaging audit, version audit, documentation check, Python suite and object suites); the delivery summary reports the archive size, SHA-256 and clean-extraction totals |

The two skipped JavaScript tests are the optional sample folder of other editors' documents and the TDL translator directory, which report their reason through the test runner. Rust workspace totals are printed by `cargo test --workspace`; each crate's tests are listed in the table above. The Python harness skips optional signing tools (OpenSSL/minisign/GPG unavailable or platform-specific), shellcheck, macOS-only shell checks, root-only permission checks and sample-document checks that need files not shipped in the delivery; each skip names its reason. No real Word, PowerPoint, Word/PowerPoint for the web, Google Docs or LibreOffice test was run for 0.4.0.0.

## Notes and limits of verification

- **Microsoft Word and PowerPoint.** For 0.4.0.1, on Windows 11 with Microsoft 365 Word started from File Explorer: double-click opening, Update pressed several times in one session (Word redrew after each), Copy in Formularly pasting into Word as a Formularly object (`ProgID Formularly.Equation`) and back into Formularly, and pictures without the editor's empty boxes. PowerPoint, multi-line equations in Word and the Office.js add-in panes were not run in the real programs for 0.4.0.1; their cases are in [TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md) with the normal-start rule (a Word started from a script inherits that script's job and can start the object server itself, which hides registration faults). **Not verified on macOS hosts or in a real web Office session.**
- **Windows was run natively; macOS was not.** For 0.4.0.1 everything was built on Windows 11 (build 26300) with Rust 1.100.1 (MSVC): all programs, the engine bundle and the MSI, which was installed, upgraded with Formularly running and uninstalled with both answers to the data question; every suite in the table above ran there. macOS: the `.app` bundle, code-signing/notarisation and launcher scripts are covered by syntax checks, dry runs, static portability checks and plist validation only.
- **Native window host and Linux packages.** For 0.4.0.0 the Linux `.deb` and AppImage were built with the real Linux binary and window host and checked under Xvfb with WebKitGTK 4.1 (see the history table); they were not rebuilt for 0.4.0.1. On Windows the WebView2 window host was built and used for 0.4.0.1.
- **Optional tools and providers** (PowerShell, code-signing tools, a local speech/OCR provider) gate their own checks and report skips with the reason; skipped counts are always reported.
- **Node versions:** 0.4.0.1 ran the JavaScript suite on Node 26.15.1 (Windows); 0.4.0.0 ran on Node 22.14.0 (Linux). Node 20+ is the supported minimum for development; the shipped binary does not need Node.
- **Why Python helpers remain:** the Python parity harness for chemistry (`run_acceptance.py`), the Playwright browser E2E scripts and the packaging/CI tooling tests check development and release processes rather than application behaviour; they never ship and are not needed to run Formularly. Every application behaviour is covered by Rust or Node tests.
- **Data files and formats:** format versions in `data/` are unchanged by the 0.4.0.1 release; the acceptance fixtures are used as-is.
