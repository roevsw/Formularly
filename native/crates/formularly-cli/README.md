# formularly-cli

The native command line application for Formularly. The `formularly` binary
starts the local web app and API server, exports and converts documents with
Formularly's own equations, runs the MCP server, opens equation files in a
running window, checks Office add-in readiness and installs desktop
integration files. It contains no Python: all mathematics, layout and
chemistry run in the embedded JavaScript engine through `formularly-js`.

## Commands

```
formularly --version
formularly serve [--host 127.0.0.1] [--port 8000] [--https] [--open] [--no-browser] [--mcp-port N]
formularly export --format <docx|pptx|odt|svg|png|latex> --input FILE [--out FILE] [--picture emf|wmf|png]
formularly export --format docx --latex "x^2" --out equation.docx
formularly convert to-own <input.docx|pptx> [--out FILE]
formularly convert to-word <input.docx|pptx> [--out FILE]
formularly inspect <file.docx|pptx|odt>
formularly validate <file.docx|pptx|odt>
formularly selftest [--json]
formularly mcp [--stdio|--http] [--host 127.0.0.1] [--port 8765]
formularly mcp --call solve_equation '{"equation": "x^2 - 5x + 6 = 0"}'
formularly open <file|formularly://address> [--mode panel|window] [--no-start] [--print-url] [--json]
formularly office doctor [--repo DIR] [--json]
formularly office cert <ensure|status|verify|trust|untrust|export> [--dir DIR]
formularly office sideload <install|uninstall|status> [--app word|powerpoint|both]
formularly doctor [--install-dir DIR] [--scope auto|machine|user] [--snapshot FILE] [--plan FILE] [--check-ole FILE] [--json]
formularly examples [--out DIR] [--list]
formularly install [--prefix DIR] [--user] [--dry-run]
formularly uninstall [--prefix DIR]
```

Exit codes follow the historical command line: `0` success, `1` failed
operation or invalid package, `2` usage error, `3` no running instance for
`open --no-start`, `4` hand-off delivery failure, `5` server start failure.

## Behaviour

* **Own equations by default.** `export` writes `.docx`, `.pptx` and `.odt`
  files whose equations are Formularly objects: an embedded
  `Formularly.Equation` OLE object, an EMF vector picture by default (WMF or
  PNG with `--picture emf|wmf|png`, and the server's `picture` field), and the
  canonical payload in the `customXml` store (`<feq:equations
  xmlns:feq="urn:formularly:equation:1">`). PNG pictures carry the payload
  in `iTXt formularly.equation` and `tEXt formularly.metrics`. The picture
  geometry and the slide frame come from the layout at the equation's font
  size; PowerPoint equations are built at the requested size (28 pt minimum,
  scaled only when one equation would not fit a slide).
  No Word equation markup is emitted unless `--word-equations` is passed.
  `convert to-own` turns Word equations (OMML, including PowerPoint `a14:m`)
  into own objects; `convert to-word` turns them back into clean OMML.
* **Payloads** use the shared `formularly-equation` version 1 schema with the
  four content hashes (`ast`, `semantic`, `format`, `payload`), checked on
  every `validate`/`inspect` run.
* **Windows command line.** `formularly.exe` stays a GUI-subsystem program;
  the separate console-subsystem `formularly-console` binary is installed as
  `formularly.com` beside it, runs the real executable with inherited standard
  handles, waits and returns its exit code, and `formularly.cmd` prefers it.
* **Server.** `serve` binds loopback, writes the per-user instance state file
  (`formularly-instance-v1`) atomically, removes it on exit, and exposes
  `/api/health`, `/api/tools`, `/api/tools/call`, `/api/export/{docx,pptx,svg,png}`,
  `/api/presets`, the authenticated hand-off API (`/api/handoff/*`), static
  `app/`, `office/` and `data/` files with `ETag`, `Last-Modified` and
  `Cache-Control` revalidation, and optional HTTPS with a generated localhost
  certificate. `--mcp-port` adds the MCP HTTP endpoint.
* **MCP.** JSON-RPC 2.0 over stdio (newline or `Content-Length` framed) and
  HTTP (`POST /mcp`, `GET /health`, `GET /tools`) with `initialize`, `ping`,
  `tools/list`, `tools/call`, `resources/list` and `prompts/list`. The tool
  catalogue covers 27 maths, render and chemistry tools backed by the embedded
  engine; results are returned as text content and structured content.
* **Office tools.** `office doctor` checks manifests, task panes, shared
  assets, a live or spawned local server (`/api/health`, `/api/tools`,
  `/api/export/*`), the development certificate and system registration;
  `office cert` creates, verifies (real TLS handshake), exports and trusts the
  localhost certificate; `office sideload` stages or installs the Word and
  PowerPoint manifests.
* **Installation doctor.** `doctor` checks a Windows installation without changing it: the installed executable and support files, the `Formularly.Equation` class and file association in both registry views, the Programs and Features entry, the Start-menu and desktop shortcuts and the per-user data folders. `--snapshot FILE` reads registry values, files, shortcuts and activation data from JSON (including a dry-run installation plan), `--plan FILE` validates the installation against a dry-run plan, and `--check-ole FILE` adds the JSON report from `scripts/windows/check-ole.ps1`. `--json` prints a machine-readable report; the exit code is 0 when no check failed and 1 otherwise.
* **Examples.** `examples` writes nine files (`quadratic-formula.eqe/.tex/.svg/.png/.docx`,
  `equation-samples.docx/.pptx/.odt/.eqe`), all with own equations.
* **Install helpers.** `install` copies the binary, app, Office add-ins, data
  and examples into a prefix and writes the desktop entry, MIME file, icon,
  man page and AppStream metadata; `uninstall` removes exactly the files
  recorded in the manifest.

## Integration

The crate depends on `formularly-core` (version, canonical JSON, hashes,
payload validation, store reader/writer, render derivation) and `formularly-js`
(embedded QuickJS engine implementing `MathEngine`). Its own modules are split
so the document writers (`packages.rs`), server (`serve.rs`) and MCP layer
(`mcp.rs`) can be replaced by or delegated to `formularly-ooxml` and
`formularly-server` without changing the command line surface.

## Tests

```
cargo test -p formularly-cli
```

Unit tests cover option parsing, payload/canonical hashing, PNG/SVG metadata,
package helpers, HTTP parsing and date formatting, MCP protocol handling,
base conversion, calendar helpers, URL parsing and layout metrics. Integration
tests in `tests/cli.rs` run the built binary end to end: all export formats,
Word/own conversion round trips, validation, MCP stdio and HTTP, the local
server API and cache headers, hand-off delivery and replay protection, the
Office certificate and sideload cycle, the readiness check, examples and the
install/uninstall prefix cycle.
