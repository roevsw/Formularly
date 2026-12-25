# formularly-desktop

The native desktop shell of Formularly.

`formularly-desktop` starts the local Formularly service, shows the editor in
Formularly's own native window (hosted by the system web view in the
`formularly-window` program), and hands `formularly://` links, equation
markers and `.eqe`/`.fqeq` files to the window that is already running. Any
tool can also be detached into a native focus window of its own. It is a plain
Rust binary: no scripting runtime, no browser automation driver and no
bundled browser are needed.

## Starting the application

```
formularly-desktop [options] [file.eqe | formularly://... | https://...#open=...]
```

Typical ways the shell is invoked:

| Entry point | Command line |
|---|---|
| Desktop shortcut | `formularly-desktop` |
| `formularly://` link | `formularly-desktop --open-url "formularly://open?token=..."` |
| Equation marker | `formularly-desktop --open-object "formularly://equation/eq_..."` |
| `.eqe` file association | `formularly-desktop --open-file "/path/to/equation.eqe"` |

The shell looks for the service executable in this order: `--server-bin`,
`FORMULARLY_SERVER_BIN`, a `formularly` executable next to the shell binary,
then `formularly` on `PATH`. It runs:

```
formularly serve --host <host> --port <port> [--https] [--mcp-port <port>] [-v]
```

and waits for `GET /api/health` to report `{"ok": true, "name": "Formularly"}`
before opening the window. When the window is closed (Ctrl+C, termination
signal or console close), the service is stopped and the instance record is
removed.

## Options

```
--version            print the Formularly version and exit
-h, --help           show the option list and exit
--port PORT          preferred server port (default 8000; 8443 with --https;
                     0 picks any free port)
--host HOST          address to listen on (default 127.0.0.1)
--https              serve HTTPS using the local development certificate
--mcp-port PORT      also expose the MCP HTTP endpoint on this port
--no-browser, --no-window
                     do not open a window or browser
--browser            open the web app in the default browser instead of the native window
--new-instance       start a new server even if Formularly is already running
--mode MODE          opening mode stored with the request: panel, window or auto
--check              show folders, port and instance state without starting
--dry-run            print what would be started and opened, then exit
--server-bin PATH    use this formularly executable for the local service
-v, --verbose        forward request logging to the service
--open-url URL       open a formularly:// or web deep link
--open-object VALUE  open an equation object marker or file
--open-file PATH     open a .eqe equation file
--focus TOOL         open a tool in a native focus window of its own:
                     equation, calculator, chemistry, solve, graph,
                     handwriting, library, periodic or history
--focus-window ID    name the focus window in its address (&win=ID)
```

An explicitly requested port that is taken by another program is reported;
the default port falls back to an operating-system assigned free port. A
Formularly service already listening on the port is reused.

## Opening links and files

* `formularly://open?token=fq1.<payload>.<signature>` and
  `http(s)://<host>/#open=<token>` open the editor at the signed token.
* `formularly://equation/<id>?doc=...&rev=...&mode=...` and
  `formularly://open?id=...` ask the local service to mint a token for that
  equation id through `POST /api/open/request`.
* `.eqe` and `.fqeq` files are read locally; a sidecar with `ast` (or a plain
  equation document with `"type": "math"`) is posted to
  `POST /api/open/request` with its `latex` and `title`, and the returned
  token opens in the editor.

Parsing is strict: unknown or duplicate parameters, credentials in web links,
control characters and oversized links are rejected. Link signatures are
verified by the local service; the shell only checks the token shape.

## Single instance

The first shell process takes an exclusive lock on the per-user runtime folder
(`desktop-instance.lock`) and listens on a loopback TCP port with a random
256-bit secret. It writes `desktop-instance.json` (port, secret, PID, URL,
version) with mode 0600. A later launch reads the record, sends one line of
JSON with the secret and the open request, prints the result and exits, so the
running window opens the equation instead of a second copy starting. Requests
are size-limited, time-limited and rejected without the secret; a record left
by a dead process is replaced by the next launch.

`--new-instance` skips the lock and the instance record and starts a separate
service, which is what the "New Window" entry uses.

## Window and browser

The editor is shown in Formularly's own application window, created by the
native window host `formularly-window` (WebView2 on Windows, WKWebView on
macOS, WebKitGTK on Linux). One window host owns every Formularly window for
the user session: it listens on a loopback port with a random secret, writes
the port, secret and page address into `window-host.json` in the runtime
folder, and accepts control requests (`open`, `open-new`, `focus`, `ping`,
`exit`). When no host is running, the shell starts `formularly-window` beside
the current executable and waits until it reports ready. The window host
exposes `window.formularlyDesktop` to the page (`isNative`, `openWindow`,
`saveFile`, `openFile`, `print`, `setTitle`, `closeWindow`, `exit`).

`--browser` asks for the web version in the system default browser
(`xdg-open` on Linux, `open` on macOS, `cmd /C start` on Windows) instead of
the native window; `FORMULARLY_BROWSER` overrides the browser executable for
that explicit mode only. `FORMULARLY_WINDOW_BINARY` overrides the window host
program. A missing web view or window program is reported as an error; the
default mode never starts a browser.

## Focus windows

Any of the nine tools can be detached into a native window of its own. The
editor address names the tool in `focus` (`?focus=calculator`, with an
optional `&win=<id>`), and the window host shows that address in another
native window with the tool's starting size (`equation` 980×760, `calculator`
620×820, `chemistry` 920×760, `solve`, `graph`, `handwriting` and `library`
960×760, `periodic` 1240×840, `history` 760×760) and a 320×320 minimum size,
so the window can be resized freely. The tool table, labels, sizes and
address rules live in `formularly-core/src/focus.rs` and are shared with the
web app.

* `formularly-desktop --focus TOOL [--focus-window ID]` opens the normal
  window and the tool's focus window. When the shell is already running, the
  request is handed to it over the single-instance channel (request action
  `focus`, `arg` = the tool, optional `window`) and the second launch exits.
* `open_focus` asks the window host for a new native window: a
  `ControlRequest` with action `open-new`, the focus address, the tool's
  width, height and minimum size, and its title. No browser window or browser
  process is involved.
* In the editor, `app/js/desktop-bridge.js` adds `openFocus` to the injected
  `window.formularlyDesktop` object; `openFocus` calls the window host's
  `openWindow` with the same address, size and title, so the detach control
  opens a native window too. When the page runs in a plain browser it falls
  back to `POST /api/desktop/focus` and then to a browser pop-up window
  (`window.open` with the `formularly-focus` feature name and the tool's
  size).
* The shell starts the service with `FORMULARLY_DESKTOP_CHANNEL` pointing at
  `desktop-instance.json`. The service endpoints are:

  | Request | Meaning |
  |---|---|
  | `GET /api/desktop/status` | `{ "ok": true, "desktop": true|false, "desktopShell": bool, "windowHost": bool, "tools": [...], "sizes": {...} }` — whether a desktop shell or a native window host can open a focus window for this service. |
  | `POST /api/desktop/focus` `{ "tool": "calculator", "window": "w1" }` | Open a focus window: relay the request to the desktop shell managing the service, or send an `open-new` control request to the native window host in the service's runtime folder when the editor was started by the command line (`formularly serve --open --app-window`). `200` with `{ ok, url, opened }`, `400` for an unknown tool or a bad window id, `502` when the shell or host refuses, `503` (`desktop_unavailable`) when neither is present. |

  All windows of one window host share the same web view profile, so the
  editor's shared web storage and message channels reach every window: a
  focus window opens with the main window's theme and high-contrast setting,
  follows later changes, and keeps a change made in the focus window local to
  that window.

## Settings and folders

`settings.json` lives in the per-user configuration folder (see below) and is
shared with the web app and the Office add-ins:

| Field | Default | Meaning |
|---|---|---|
| `openMode` | `"panel"` | `panel` beside the document or `window` as a separate window |
| `host` | `"127.0.0.1"` | Listen address when `--host` is not given |
| `port` | `8000` | Service port recorded for add-ins |
| `tokenTtl` | `900` | Open token lifetime in seconds (30 to 86400) |
| `reuseInstance` | `true` | Hand open requests to the running window |
| `allowedOrigins` | loopback patterns and `null` | Origins accepted by the local API |

Folders follow the platform conventions and can be overridden:

| Setting | Linux | macOS | Windows |
|---|---|---|---|
| Config | `$XDG_CONFIG_HOME/formularly` or `~/.config/formularly` | `~/Library/Application Support/Formularly` | `%APPDATA%\Formularly` |
| Runtime | `$XDG_RUNTIME_DIR/formularly-<uid>` or config `run/` | config `run/` | config `run/` |
| Data | `$XDG_DATA_HOME/formularly` or `~/.local/share/formularly` | `~/Library/Application Support/Formularly` | `%LOCALAPPDATA%\Formularly` |

Environment overrides: `FORMULARLY_CONFIG_DIR`, `FORMULARLY_RUNTIME_DIR`,
`FORMULARLY_DATA_DIR`, `FORMULARLY_HOME`, `FORMULARLY_SERVER_BIN`,
`FORMULARLY_WINDOW_BINARY`, `FORMULARLY_BROWSER` (explicit browser mode),
`FORMULARLY_PROBE_TIMEOUT` and `FORMULARLY_STARTUP_TIMEOUT` (seconds).

## HTTPS

With `--https` the service serves the local development certificate. The
shell accepts that self-signed certificate for its loopback health checks and
open requests (rustls with the ring provider), matching the browser flow where
the local certificate is accepted once.

## Diagnostics

`--check` prints the version, config and runtime folders, opening mode,
instance state and port state without starting anything, and exits non-zero
when an explicitly requested port is taken by another program or the settings
file is invalid. `--dry-run` prints the exact service command line, address and
window URL that would be used.

## Library layout

| Module | Responsibility |
|---|---|
| `settings` | Folders, `settings.json`, opening mode, atomic private writes |
| `links` | `formularly://` and web deep links, markers, argument classification |
| `http` | HTTP/1.1 client for `/api/health` and `/api/open/request` (plain and TLS) |
| `instance` | Lock file, instance record, loopback IPC server and client |
| `server` | Port probes, health checks, service command line and child process |
| `window` | Native window requests (main, new and focus windows) and explicit browser launching |
| `focus` | Tool names, labels, sizes and the `?focus=<tool>` address, re-exported from `formularly-core`, and the focus-window control request |
| `args` | Command line parsing, usage and help |
| `session` | End-to-end launch, reuse, forwarding, check and shutdown flow |
| `signals` | Stop flag for Ctrl+C, termination signals and console close |

`examples/mock_formularly.rs` is a small stand-in for `formularly serve`
used by the integration tests; it is a development helper and is not installed.
