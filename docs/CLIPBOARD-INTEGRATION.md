# Integrating the clipboard module

The package keeps all encoding in plain flavour maps (`{name: bytes}`), so it
plugs into the Python service, the browser editor and the Office add-ins
without changing their architecture.

## 1. Python service

`flavours_to_wire` / `flavours_from_wire` turn a flavour map into JSON-safe
objects for HTTP routes.  The wire shape is
`{"<flavour>": {"base64": "...", "bytes": 123}}`.

```python
from formularly_clipboard import (
    EquationPayload, adopt_for_paste, build_flavours, flavours_from_wire,
    flavours_to_wire, parse_flavours,
)

def clipboard_encode(equation: dict, png: bytes | None = None,
                     svg: bytes | None = None) -> dict:
    """POST /api/clipboard/encode — payload/.eqe/record/AST in, flavours out."""
    payload = EquationPayload.from_dict(equation)
    return {"ok": True, "wire": flavours_to_wire(build_flavours(payload, png=png, svg=svg))}

def clipboard_decode(wire: dict, document_id: str | None = None,
                     png: bytes | None = None, svg: bytes | None = None) -> dict:
    """POST /api/clipboard/decode — flavours in, payload (and revision policy) out."""
    parsed = parse_flavours(flavours_from_wire(wire))
    if parsed.payload is None:
        return {"ok": False, "legacy": parsed.legacy, "issues": parsed.issues}
    payload = parsed.payload
    if document_id:
        payload = adopt_for_paste(payload, document_id=document_id, mode="copy")
    return {
        "ok": True,
        "source": parsed.source,
        "lossless": parsed.lossless,
        "payload": payload.to_dict(),
        "issues": parsed.issues,
    }
```

The existing `equation_editor.eqbridge.model.EquationRecord` bridges directly:

```python
record = EquationRecord(ast=ast, kind="inline", latex=latex, rev=rev)
payload = EquationPayload.from_record(record.to_dict())   # sidecar -> clipboard payload
record_again = EquationRecord.from_dict(payload.to_record())
```

`EquationPayload.from_eqe(doc)` / `payload.to_eqe()` cover the `.eqe` file
format used by the editor's open/save dialogs.

## 2. Editor clipboard handlers

`app/js/ui/editor.js` currently writes `text/plain`,
`application/x-equation-editor+json` and MathML HTML.  The module emits the
same legacy editor flavour (raw AST) alongside the new lossless carriers, so
existing paste paths keep working while new code reads the payload:

```js
import * as FC from '../../formularly-clipboard.js';

// inside WysiwygEditor
_handleCopy(e) {
  if (!e.clipboardData) return;
  e.preventDefault();
  const payload = FC.normalisePayload({
    ast: this.doc,
    kind: this.doc.style === 'inline' ? 'inline' : 'display',
    latex: this.getLatex(),
    ...(this.equationId ? { id: this.equationId } : {}),
  });
  this.equationId = payload.id;
  const flavours = FC.buildFlavours(payload, {
    pngBytes: this._lastPngBytes || null,
    svgBytes: this._lastSvgBytes || null,
  });
  FC.writeDataTransfer(e.clipboardData, flavours);
  this.opts.onCopy?.({ latex: this.getLatex(), payload });
}

_handlePaste(e) {
  if (!e.clipboardData) return;
  e.preventDefault();
  const parsed = FC.parseFlavours(FC.readDataTransferFlavours(e.clipboardData));
  if (parsed.payload) {
    this.loadPayload(parsed.payload);   // set doc from payload.ast, remember id/rev/size
    return;
  }
  const fallback = FC.readDataTransferFlavours(e.clipboardData);
  this.smartPaste({
    json: fallback['application/x-equation-editor+json'] || '',
    html: fallback['text/html'] || '',
    text: fallback['text/plain'] || '',
  });
}
```

`loadPayload(payload)` should adopt the identity: keep `payload.id`/`payload.rev`
when the paste stays in the same document, or call
`FC.adoptForPaste(payload, { documentId, mode: 'copy' })` for a new object.

Drag and drop uses the same pair through `FC.attachClipboardHandlers(element,
{ getPayload, pngBytes, svgBytes, onPaste, onDrop, dragSource, dragIntent })`;
`onDrop` receives `{ payload, intent, dragSource }`.

Browsers only allow string data in `DataTransfer.setData`, so `writeDataTransfer`
writes the text flavours (JSON, editor JSON, HTML, RTF, plain, LaTeX, drag
descriptor).  Pictures travel inside the HTML data URI and RTF; use
`FC.writeClipboardApi(flavours)` (async `ClipboardItem`) where binary
clipboard flavours are wanted.

## 3. Word and PowerPoint add-ins

Office.js has no direct multi-flavour clipboard API; the task pane's own editor
element receives `copy`/`paste`/`drop` events and uses
`attachClipboardHandlers` as above.

* **Paste into the document** — take `parsed.payload` and write it through the
  document writer (picture + lossless data parts).  The picture bytes to insert
  come from `FC.buildFlavours(payload, { pngBytes, svgBytes })`:
  `image/png` (payload in `iTXt`) and `image/svg+xml` (payload in
  `<metadata>`), or from the HTML/RTF carriers when a host only accepts those.
* **Copy from the document** — build the payload from the stored document data
  (`EquationPayload.from_record` sidecar or customXml JSON), then
  `build_flavours`.  If the host only exposes the rendered picture, parse the
  picture bytes: `parse_flavours({"image/png": picture})` or
  `parse_flavours({"image/svg+xml": svg})` recovers the payload when the
  picture kept its metadata.
* **Convert to Word equation** — the legacy OMML flavour
  (`application/x-omml`) is accepted by `parse_flavours` with a converter; the
  reverse direction emits OMML through the existing converter and can be
  placed next to the other flavours.

On Windows the Python side can drive the clipboard directly:

```python
from formularly_clipboard import winclip

winclip.copy_payload(payload, png=png_bytes, svg=svg_bytes)
parsed = winclip.paste_payload(converters={"omml": omml_to_ast})
```

`winclip.set_clipboard` expects canonical MIME flavours and converts them to
`Formularly Equation`, `HTML Format`, `Rich Text Format`, `PNG`,
`Unicode Text` and the remaining names in `formularly_clipboard.formats`.
`winclip.get_clipboard` returns those Windows names; pass them straight to
`parse_flavours(..., platform="windows")` or `winclip.paste_payload()`.

On macOS and Linux the host application passes the same map to its clipboard
API using `formats.to_macos_pasteboard` / `formats.to_linux_targets` and reads
back with the matching `from_*` function.

## 4. Command line and files

For scripts and manual checks:

```bash
python3 -m formularly_clipboard encode equation.json --out out --png eq.png --svg eq.svg
python3 -m formularly_clipboard decode --dir out --payload-out recovered.json
python3 -m formularly_clipboard inspect out/equation.png
python3 -m formularly_clipboard validate equation.json
```

The pack directory written by `encode` holds one file per flavour plus
`manifest.json` (flavour → file, byte count, SHA-256), which `decode --dir`
reads back.  `--system windows` adds `clipboard.cfhtml`; `--drag` adds
`drag.formularly.json`.
