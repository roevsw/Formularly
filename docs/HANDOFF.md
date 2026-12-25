# Opening equations from Word, PowerPoint and the operating system

Formularly accepts an equation from outside the app: a double-clicked `.eqe`
file, a `formularly://` address, the Word or PowerPoint add-in pane, or the
desktop wrapper. This document describes the local handoff API, the address
format, the dispatcher command line and how each surface is wired up.

## How a request travels

1. The operating system or an add-in pane invokes the dispatcher:
   `python -m equation_editor open <address-or-file>` (or a packaged binary
   with the same arguments).
2. The dispatcher validates the address and file, discovers the running
   Formularly server through its instance state file, and posts a JSON open
   request protected by the server's per-launch bearer token.
3. The server validates the request again, stores the document snapshot in a
   bounded pending-request registry, and either:
   - **panel** — sends an `open` event to the most recently active app window
     over the event stream, which loads the document into the current editor
     and brings the window forward; or
   - **window** — returns a `window_url` (`/?handoff=<id>`); the dispatcher
     opens it in Formularly's own native window (the open window in panel
     mode, a new window in window mode); the separate web version of that
     address can still be opened in a browser
     window with it), and that page claims the document by id.
4. The window loads the document, acknowledges the request so the server
   releases it, and removes the `handoff` parameter from the address.

When no server is running, the dispatcher starts one detached (`serve --port 0`)
unless `--no-start` is given, waits for the instance state file and health
ping, then delivers the request.

## Address format

```
formularly://edit?file=<percent-encoded path>&mode=panel&origin=word&title=Roots
formularly://open?path=<percent-encoded path>&mode=window
```

- Scheme and action: `formularly:` with host `edit` or `open` (both accepted;
  `open` is an alias kept for callers that use a verb).
- `file` (or `path`): absolute path to a document, or a local `file://`
  address. Relative paths, control characters, fragments, credentials and
  unknown parameters are rejected.
- Allowed document types: `.eqe`, `.json`, `.tex`, `.latex`, `.txt`, `.mml`,
  `.xml`. The resolved file must exist, be a regular file and be at most 5 MiB
  of UTF-8 text. Runtime state files are never accepted as documents.
- `mode`: `panel` (default) or `window`.
- `origin`: optional label such as `word`, `powerpoint`, `web`, `desktop`
  recorded with the request and shown in the status message.
- `title`: optional display title, at most 200 characters.
- `id`: optional 32 hexadecimal character request id; the dispatcher generates
  one otherwise. A request id is single-use; reusing it returns `409`.

Build addresses with `equation_editor.handoff.build_handoff_url(...)` or
`handoffUrlFor(...)` in `office/shared/handoff-link.js` so that spaces, `+`,
`#`, `%`, `&` and non-ASCII characters are encoded consistently. A raw `+` in
a query value decodes to a space; use `%2B` for a literal plus.

## Dispatcher command line

```
python -m equation_editor open <address-or-file> [options]
```

| Option | Meaning |
|---|---|
| `--mode panel\|window` | Overrides the mode in the address. |
| `--origin LABEL` | Records a source label (for example `word`). |
| `--no-start` | Fail instead of starting a server when none is running. |
| `--port N` | Port used when starting a server (`0` picks a free port). |
| `--state-dir DIR` | Directory holding the instance state file. |
| `--timeout S` | Seconds to wait for a started server (default 20). |
| `--print-url` | Print the address instead of opening a browser window. |
| `--no-browser` | Never open a browser window. |
| `--json` | Print one JSON result object (ASCII-only, safe for any console). |

Exit codes: `0` delivered or URL opened, `2` invalid address or document,
`3` Formularly is not running, `4` delivery or authentication failure,
`5` the server did not start.

`--json` success object:

```json
{"ok": true, "action": "delivered", "request_id": "…", "mode": "panel",
 "url": "http://127.0.0.1:51234/?handoff=…", "instance": {"pid": 1234, "port": 51234},
 "opened_browser": false}
```

`action` is `delivered` when an existing window received the document, or
`open_url` when `url` must be opened in a window.

## HTTP API

All endpoints live under `/api/handoff/` on the local server and are only
enabled when the server listens on a loopback address (`127.0.0.1`,
`localhost`, `::1`). Requests must carry a loopback `Host` header with the
server port; other hosts are rejected to defeat DNS rebinding.

| Method | Path | Who may call it | Purpose |
|---|---|---|---|
| `GET` | `/api/handoff/ping` | anyone on loopback | Liveness and instance id for discovery. |
| `GET` | `/api/handoff/session` | same-origin pages, local clients | Returns the bearer token for the add-in pane or desktop wrapper. |
| `GET` | `/api/handoff/events?client=<id>` | same-origin pages | Server-sent events: `hello` then `open` events. |
| `POST` | `/api/handoff/activity` | same-origin pages | Marks a window as active so panel requests target it. |
| `POST` | `/api/handoff/open` | bearer token | Validates and queues an open request. |
| `GET` | `/api/handoff/requests/<id>/document` | same-origin pages | Returns the queued document text and metadata. |
| `POST` | `/api/handoff/requests/<id>/ack` | same-origin pages | Releases a queued request after loading. |

"Same-origin" means the `Host` is loopback, `Sec-Fetch-Site` (when present)
is `same-origin` or `none`, and `Origin`/`Referer` (when present) match the
server's own origin. Non-browser local clients that send no origin headers
are accepted. No CORS headers are returned, so a cross-origin page cannot
read any response.

`POST /api/handoff/open` requires `Authorization: Bearer <token>`,
`Content-Type: application/json` and at most 64 KiB of JSON:

```json
{"request_id": "32 hex chars", "path": "C:\\Users\\me\\eq.eqe",
 "mode": "panel", "issued_at": 1700000000, "origin": "word", "title": "Roots"}
```

`issued_at` is a Unix timestamp and must be within 300 seconds of the server
clock. Response:

```json
{"ok": true, "request_id": "…", "mode": "panel", "action": "delivered",
 "delivered": 1, "client_id": "…", "window_url": "http://127.0.0.1:51234/?handoff=…",
 "document_url": "/api/handoff/requests/…/document"}
```

Errors are JSON objects `{"ok": false, "code": "…", "error": "…"}` with the
matching HTTP status:

| Status | Codes |
|---|---|
| 400 | `invalid_json`, `invalid_body`, `unknown_field`, `missing_field`, `invalid_path`, `relative_path`, `invalid_mode`, `invalid_parameter`, `invalid_request_id`, `invalid_issued_at`, `invalid_url`, `unknown_parameter`, `duplicate_parameter`, `missing_parameter`, `unsupported_scheme`, `invalid_action`, `token_in_url`, `invalid_client_id` |
| 401 | `authentication_failed` (with `WWW-Authenticate: Bearer`) |
| 403 | `host_not_allowed`, `forbidden_origin`, `forbidden_path`, `non_loopback_bind` |
| 404 | `file_not_found`, `unknown_request`, `unknown_endpoint`, `handoff_disabled` |
| 409 | `replayed_request` |
| 413 | `file_too_large`, `request_too_large` |
| 415 | `unsupported_file_type`, `unsupported_media_type` |
| 422 | `invalid_encoding` |
| 429 | `too_many_requests` (more than 32 pending requests or 32 MiB queued) |

Document responses contain `name`, `title`, `format` (`eqe`, `mathml` or
`latex`), `text`, `sha256`, `size`, `path`, `mode` and `origin`. Events carry
only metadata, never file contents.

## Instance state and discovery

A running server writes `instance.json` into a private per-user directory:

| System | Directory |
|---|---|
| Windows | `%LOCALAPPDATA%\Formularly\runtime` |
| macOS | `~/Library/Application Support/Formularly/runtime` |
| Linux | `$XDG_RUNTIME_DIR/formularly` or `$XDG_STATE_HOME/formularly/runtime` |

`FORMULARLY_RUNTIME_DIR` overrides the location. The directory is created
with private permissions and the state file is written atomically with
mode `0600` (POSIX); readers reject state files that are group- or
world-accessible or owned by another user. The file contains the port, pid,
scheme, version, instance id and bearer token. Discovery reads it, checks
file safety, then calls `/api/handoff/ping` and compares the instance id, so
a stale file left by a crashed server is ignored. On shutdown the server
removes the file only when it still belongs to that instance.

## Wiring the operating system

Installers register the handler commands below; `%1`/`%u`/`%U` is the address
or file the system passes to the handler.

- **Windows** — per-user registry entries under `HKCU\Software\Classes`:
  - `formularly` key: `URL Protocol` value, `shell\open\command` =
    `"<pythonw>" -m equation_editor open "%1"` (or the packaged executable
    with `open "%1"`).
  - `.eqe` key: default value `Formularly.EQE`, `shell\open\command` =
    `"<pythonw>" -m equation_editor open "%1"`.
- **macOS** — the app bundle declares `CFBundleURLTypes` with scheme
  `formularly` and `CFBundleDocumentTypes` for `.eqe`; both pass the address
  or file path to the same dispatcher command.
- **Linux** — a `.desktop` entry with `Exec=… open %u`, `MimeType=x-scheme-handler/formularly;application/x-formularly-eqe;`
  registered with `xdg-mime`/`update-desktop-database`.

The dispatcher works with a checkout (`python -m equation_editor open …`) and
with a frozen build that exposes the same `open` subcommand.

## Browser client

`app/js/handoff-client.js` is imported by `app/js/app.js` during boot:

- `?handoff=<id>` in the address claims that request, loads the document into
  the editor, acknowledges it and clears the parameter.
- Otherwise the client connects to `/api/handoff/events?client=<id>`; an
  `open` event claims the request in the existing window and calls
  `window.focus()`.
- Focus and visibility changes post `/api/handoff/activity` so the most
  recently used window receives panel requests.
- Documents are applied through the same formats the file picker accepts:
  `.eqe`/`.json` AST, MathML, or LaTeX text.

Window focus is best-effort: browsers may decline to raise a background
window. The document is still loaded in that window.

## Office add-in pane

`office/shared/handoff-link.js` lets the Word/PowerPoint add-in pane hand the
current document or an exported `.eqe` to Formularly:

```js
import { openInFormularly, handoffUrlFor } from '../shared/handoff-link.js';

// Panel beside the document, or a separate window.
await openInFormularly({ path: 'C:\\Users\\me\\paper.eqe', mode: 'panel', origin: 'word',
                         openWindow: url => window.open(url, '_blank', 'noopener') });

// Fallback when the local API is not reachable: let the OS handler start the app.
location.href = handoffUrlFor('C:\\Users\\me\\paper.eqe', { mode: 'window', origin: 'word' });
```

The pane is served by the same local server, so `/api/handoff/session` is
same-origin and returns the bearer token for the open call. In Word or
PowerPoint for the web the pane runs in the browser at
`https://localhost:8443`; the same calls work and `panel` loads into an open
Formularly tab, while `window` opens a second window or tab.

## Desktop wrapper

The wrapper can either let the operating system call the dispatcher command
or call the API itself using the state file for the port and token:

- `POST /api/handoff/open` with the same JSON body.
- `action: "delivered"` — focus the existing `BrowserWindow` (the page also
  calls `window.focus()`); the pending document arrives over the event stream.
- `action: "open_url"` — create a new window (or reuse one) and load
  `window_url`; that page claims the document by id.

## Security

The threat model, controls and residual risks are in
[HANDOFF-SECURITY.md](HANDOFF-SECURITY.md). In short: loopback-only binding,
per-launch 256-bit bearer tokens kept out of URLs and logs, Host/Origin/
`Sec-Fetch-Site` checks, JSON-only bodies, single-use request ids with a
300-second timestamp window, strict path validation, bounded queues and
private state files.

## Testing

```
python3 -m unittest discover -s tests -p 'test_handoff.py' -v
node --test tests/js/handoff-client.test.mjs tests/js/handoff-link.test.mjs
```

The Python suite covers address and path validation, state-file safety,
registry limits and concurrency, the HTTP authentication/origin/host matrix,
replay and expiry, event delivery and target selection, the CLI and a real
start-deliver-ack-shutdown cycle. The Node suite covers the browser
client and the add-in helper with fake fetch/EventSource objects.
