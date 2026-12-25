# Desktop shell

Formularly's desktop application is native Rust. The `formularly` executable
starts the local service and opens the editor in Formularly's own application
window through the `formularly-window` window host:

- `native/crates/formularly-desktop` — desktop shell and single-instance
  handover for `formularly://` links and `.eqe` equation files;
- `native/crates/formularly-window` — native window host using WebView2 on
  Windows, WKWebView on macOS and WebKitGTK on Linux, with native file dialogs
  and print support;
- `native/crates/formularly-window-ipc` — window record, control channel and
  launcher helpers shared by the shell and the window host.

From a source checkout, either run the application directly:

```bash
cargo run --release -p formularly-cli -- serve --open --app-window
```

or use the development launcher in this folder, which builds both programs
when needed:

```bash
node desktop/main.js
```

The separate web version keeps running in a browser with
`formularly serve --open`. The files under `desktop/build/` are the generated
icon resources shared with the platform packages; see `packaging/`.
