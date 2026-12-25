# Integrations guide

## Summary

| Host | Location | How it works | Tested here? |
|---|---|---|---|
| Web / PWA | `app/` | Zero-build ES modules; installable via manifest + service worker | ✅ Chromium E2E |
| Native service | `native/crates/formularly-server`, `formularly serve` | Static app + JSON API + exports + OCR + SSE collab | ✅ Rust + Node tests |
| MCP server | `native/crates/formularly-mcp`, `formularly mcp` | JSON-RPC 2.0 stdio + HTTP, 43 tools | ✅ Rust + Node tests |
| Word | `office/word-addin/` | Office.js taskpane; inserts Formularly own equations (object + vector picture + payload) through the local service; PNG carrier on Mac/web, EMF on Windows desktop; explicit Convert to Word equation | 🟡 mock-host + browser preview; real host not verified |
| PowerPoint | `office/powerpoint-addin/` | Own equation slide (`p:graphicFrame`/`p:oleObj` + picture fallback + payload) via `insertSlidesFromBase64`; shape tags/customXml metadata | 🟡 mock-host + browser preview; real host not verified |
| Google Docs | `integrations/google-docs/` | Apps Script sidebar; PNG via `/api/export/png`; Document Properties + image description tags | ❌ needs Google account |
| LibreOffice | `integrations/libreoffice/` + `dist/formularly-libreoffice.oxt` | UNO extension; image + user properties + description tag; clipboard workflow | ✅ headless LibreOffice 26.8 (Linux) |
| Windows VSTO | `integrations/vsto/` | C# VSTO/COM + WebView2; double-click selection heuristic | ❌ needs Windows/VS |
| Desktop | `native/crates/formularly-window` + `formularly-desktop` | Native window host with WebView2 / WKWebView / WebKitGTK; explicit error when the web view runtime is missing | 🟡 Linux host exercised headless under Xvfb; Windows/macOS not verified |

## Office add-in setup (Word/PowerPoint)

```bash
formularly serve --https --host 127.0.0.1 --port 8443 --mcp-port 8765
```

1. The server generates a self-signed certificate in the per-user certificate folder (`%LOCALAPPDATA%\Formularly\certificates` on Windows, `~/Library/Application Support/Formularly/certificates` on macOS, `~/.local/share/formularly/certificates` on Linux). Trust it locally, or set `FORMULARLY_TLS_CERT` and `FORMULARLY_TLS_KEY` to your own certificate (e.g. from `mkcert localhost 127.0.0.1`). See [STORAGE.md](STORAGE.md).
2. Sideload:
   - Word: Insert → Get Add-ins → My Add-ins → Upload My Add-in → `office/word-addin/manifest.xml`.
   - PowerPoint: same with `office/powerpoint-addin/manifest.xml`.
3. Manifests use `https://localhost:8443/office/...`. To host elsewhere, run `scripts/patch_manifest_urls.py` (or edit manifests) with your base URL.

### Word workflow details

- **Insert**: taskpane parses LaTeX with the core engine → calls `insertEquation` in `office/shared/word-addin.js` → asks `POST /api/export/docx` for a one-equation own-object document (OLE object, vector picture, payload; `picture: "png"` on Mac/web and `"emf"` on Windows desktop) → `Range.insertFileFromBase64(..., "Replace")` → stores metadata in `document.customXmlParts`. No OMML and no content control are written.
- **Load**: reads the selected own equation (`readOwnEquationAtSelection`: id from the object/alt text, AST from customXml or the object payload), or a legacy content control / native Word equation as a fallback.
- **Update**: `saveEquation` rebuilds the own equation with the same id and revision + 1 through `/api/export/docx` and replaces the selection/control; the new picture uses the same host picture carrier.
- **Protected View**: a downloaded document opens in Word's Protected View where embedded-object activation is blocked; the pane tells the user to click **Enable Editing** first.
- **Native equations**: selection without an own object is read via `Range.getOoxml()` and parsed by `parseOmml` (`app/js/core/omml.js`); updating adopts it as a Formularly own equation.

### PowerPoint workflow details

- **Insert equation slide**: taskpane POSTs to `/api/export/pptx` with `{title, latex, ast, inline, picture}`. The service builds a one-slide deck with a `p:graphicFrame` → `p:oleObj progId="Formularly.Equation"` + `p:embed` and a `p:pic` picture fallback (EMF on Windows desktop, PNG on Mac/web) carrying the payload, plus customXml metadata. The taskpane converts it to base64 and calls `Presentation.insertSlidesFromBase64(base64, {formatting:'UseDestinationTheme'})`.
- **Attach metadata**: `shape.tags.add("eqe.id", ...)`, `eqe.rev` etc. + `shape.customXmlParts.add(...)` when PowerPointApi 1.7 is supported.
- **Load metadata**: reads tags/customXml from the selected shape; restores LaTeX/AST.
- **In-place edits**: on Windows desktop double-click the equation frame (OLE server); elsewhere update the deck with `formularly update deck.pptx --id ID --latex TEX` or open it in Formularly. A browser host cannot launch an external program from a picture double-click; the add-in pane action is the edit entry point.

## Google Docs

Files: `integrations/google-docs/{appsscript.json,Code.gs,Sidebar.html,README.md}`. Deploy Apps Script bound to a Doc, set Script Property `EQUATION_SERVICE_URL` to a public HTTPS instance of Formularly, open **Formularly → Open equation editor**. Sidebar previews with KaTeX CDN and calls `google.script.run` methods; images come from `/api/export/png`; source LaTeX stored in Document Properties keyed `eqe:<id>`; image description `eqe:v1:<id>` enables **Update selected**.

## LibreOffice

Files: `integrations/libreoffice/` and `dist/formularly-libreoffice.oxt`. Install via **Tools → Extensions → Add**. The Python UNO script (`Scripts/python/equation_editor_uno.py`) runs from the macro selector or menu:
- **Insert Equation from Clipboard** — reads LaTeX from clipboard, fetches PNG from `/api/export/png`, inserts anchored image, stores record in user-defined document properties, tags description.
- **Replace Selected Equation from Clipboard** — replaces selected picture graphic with newly rendered one.
- **Edit Selected Equation in Formularly** — opens browser editor with `?latex=...` and copies LaTeX.
- **Copy LaTeX of Selected Equation**.
Set `EQUATION_SERVICE_URL` env var or default `http://127.0.0.1:8000`. The `.oxt` menu URLs use `location=user`; copy the script to your user Scripts/python folder if the menu does not resolve.

## VSTO / COM

See `integrations/vsto/README.md`. Word add-in performs ribbon commands and a WebView2 pane; heuristic double-click detection opens the pane when selection is inside `OMaths`. Build on Windows with VSTO workload; source not compiled here. The COM/OLE desktop path itself is the `Formularly.Equation` out-of-process server, not VSTO.

## Desktop / PWA

- PWA: serve app over HTTPS/localhost and use browser install; `app/manifest.webmanifest` + `app/sw.js` (network-first cache). Works offline after first load for core editing (CAS server calls require Python service).
- Native window: `formularly` (no command, or `formularly serve --open --app-window`) and `formularly-desktop` start the local service and show the editor in Formularly's own window through the `formularly-window` host: WebView2 on Windows, WKWebView on macOS and WebKitGTK 4.1 on Linux. The host provides native Open/Save dialogs, printing, several windows for detached tools and an explicit error dialog when the web view runtime is unavailable; it never falls back to a browser window. `formularly serve --open` without `--app-window` runs the separate web version in the default browser.
- Development launcher: `node desktop/main.js` builds and starts the same Rust programs (`formularly-cli` and `formularly-window`) from a source checkout; the desktop shell no longer uses Electron or a Python service.
