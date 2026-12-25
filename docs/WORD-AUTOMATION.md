# Formularly equation objects in Microsoft Word — automation reference

This document describes the Word side of Formularly's picture-carrier automation
toolkit: the lossless payload record, the three carriers stored in a `.docx`
package, the inline and display anchors, the local automation service, and the
three Word hosts generated from one contract (VBA template for Windows and
macOS, VSTO add-in for Windows, AppleScript hook for macOS).

The toolkit in `equation_editor/formularly_word` drives SVG/PNG equation
pictures through the `/api/automation/*` contract. The installed native
application serves the same endpoints (with the editing session and macOS
pasteboard endpoints) in `native/crates/formularly-cli/src/serve.rs`, so the
generated Word and PowerPoint for Mac VBA projects and AppleScript hooks run
against the installed app; `python -m equation_editor.formularly_word serve
--port 8000` remains an optional development host with the Flat OPC and OMML
conversion helpers. On Windows the installed app's default Word path is
Formularly's own `Formularly.Equation` OLE object with the Office.js add-in
panes and the native `/api/open`, `/api/ole` and `/api/automation` service
described in [WORD-POWERPOINT.md](WORD-POWERPOINT.md). The generated VBA,
VSTO and AppleScript sources were not executed in real Word or PowerPoint;
their checks are listed in section 10.

## 1. Behaviour

An equation in a Word document is Formularly's own picture object:

- Formularly draws it: an SVG original (sharp at every zoom level and in print)
  with a PNG raster fallback. Nothing is re-typeset by Word.
- The lossless record (JSON AST, metadata, revision, LaTeX source, rendered
  geometry) is stored inside the package and inside the picture itself.
- Inline pictures are lowered by the equation's baseline distance through the
  run property `w:position`, using half-points: `w:position = -round(baseline_pt * 2)`.
  The picture is inserted at the size the layout engine reported, so it scales
  with the font size chosen when the equation was rendered; **Format All
  Equations** re-renders at the document's `Formularly.FontSize` and
  `Formularly.Color` values.
- Display equations sit in their own paragraph, centred, or — when numbered —
  laid out with a centre tab stop at half the text width and a right tab stop at
  the right margin. The number is a standard `SEQ Equation \* ARABIC` field
  wrapped in a bookmark named `meqnum_<id>` (40 characters at most), so Word's
  own cross-reference fields (`REF <bookmark> \h`) keep working.
- No content control, no locked wrapper and no OMML is used for the equation
  itself. Backspace or typing next to an equation cannot delete a container, and
  double-click never reaches Word's equation editor.
- **Convert to Word Equation** is a separate, explicit command. It asks the
  service for native OMML and replaces the selected picture only when invoked.

## 2. The lossless record (`eqe.payload/1`)

One equation is one JSON object:

| Field | Meaning |
|---|---|
| `format` | `eqe.payload/1` |
| `id` | UUID (`0f0c…`) or the short legacy form `eq_` + 12 Crockford characters |
| `rev` | Revision counter, 1 or greater; bumped on every update |
| `ast` | Formularly editor AST (see `docs/FILE-FORMAT.md` in the project) |
| `latex` | Optional LaTeX source kept for rendering and conversion |
| `display` | `true` for a display equation, `false` for inline |
| `language` | Readable spoken form used for alternative text |
| `source`, `origin`, `host` | Provenance (`editor`, `word`, …) |
| `updatedAt` | UTC timestamp |
| `metrics` | `width_pt`, `height_pt`, `baseline_pt`, `font_size_pt`, `dpi` |
| `sha256` | SHA-256 of the canonical AST JSON |
| `extra` | Any additional keys, preserved as-is |

Canonical JSON uses UTF-8, sorted keys and no insignificant whitespace, so the
same AST always produces the same bytes and the same hash.

`baseline_pt` is the distance from the bottom edge of the picture up to the
equation's baseline. Word places the bottom edge of an inline picture on the
text baseline, so the picture run is lowered by that distance. Geometry
conversions:

- `width_emu = round_half_up(width_pt × 12700)`, `height_emu = round_half_up(height_pt × 12700)`
- `width_twips = round_half_up(width_pt × 20)`, `height_twips = round_half_up(height_pt × 20)`
- `position_half_points = -round_half_up(baseline_pt × 2)`
- `baseline_record_16ths = round_half_up(baseline_pt × 16)`

Rounding is half-up (away from zero on halves), matching the browser and the
picture renderer. For the measured 96 × 35 pt quadratic with a 12 pt baseline
this gives 1 219 200 × 444 500 EMU, 1 920 × 700 twips, `w:position = -24` and
a baseline record of 192 sixteenths. Renderers that pad the picture bottom to
an exact half-point report the padded height and depth, so the same formulas
hold.

## 3. Carriers inside the document

The same record is written to three places, in this precedence order when read
back:

1. **`customXml` part** — root `<eqe:equation>` in the per-equation namespace
   `urn:eqe:equation:v1:<id>`:

   ```xml
   <eqe:equation xmlns:eqe="urn:eqe:equation:v1:0f0c…"
       id="0f0c…" rev="3" schema="eqe.equation/1" host="word"
       display="true" source="editor" origin="editor"
       updatedAt="2026-01-01T12:00:00Z">
     <eqe:ast format="eqe-json/1">{…canonical JSON AST…}</eqe:ast>
     <eqe:latex>…</eqe:latex>
     <eqe:language>…spoken form…</eqe:language>
     <eqe:metrics format="eqe-metrics/1">{"baseline_pt":12.0,…}</eqe:metrics>
     <eqe:sha256>…</eqe:sha256>
   </eqe:equation>
   ```

   Parts written by earlier builds are also read: `<meq:equations>` in
   `urn:openmath:eq:1` (selected by equation id) and metadata parts without
   metrics or LaTeX. The tag prefix `meq:` is accepted wherever `eqe:v1:` is.

2. **Picture media** — the PNG fallback stores the record in a UTF-8 `iTXt`
   chunk keyed `formularly` (reading also accepts `tEXt` and `zTXt`); the SVG
   original stores it in `<metadata id="formularly-eqe" data-format="eqe-json/1">`.
   A picture copied without its `customXml` part is therefore still editable.
   Pictures produced by the project's picture renderer (`formularly.equation`
   PNG chunk, `<metadata id="formularly-equation">` with schema
   `formularly.equation.picture/1`) are read as well and mapped onto the same
   record; writing our carrier beside it never overwrites that metadata.

3. **Alternative text** — always ends with the identity anchor
   `[eqe:v1:<id>#r<rev>]` and keeps a readable description before it, for
   example `x squared plus y squared equals z squared [eqe:v1:…]`. Free text may
   also carry a self-contained compressed token `eqe:p1:<base64url(zlib(json))>`.

Reading a selection tries `customXml`, then the media metadata inside
`Range.WordOpenXML`, then a token in the alternative text. Every carrier is
validated (id, revision, JSON shape, content hash) before it is accepted.

## 4. Word anchors in detail

### 4.1 Inline picture run

```xml
<w:r>
  <w:rPr><w:position w:val="-24"/></w:rPr>
  <w:drawing>
    <wp:inline distT="0" distB="0" distL="0" distR="0">
      <wp:extent cx="1219200" cy="444500"/>
      <wp:docPr id="1" name="Formularly Equation …"
                descr="x squared … [eqe:v1:…#r1]"/>
      <a:graphic><a:graphicData uri="…/picture">
        <pic:pic>
          <pic:blipFill>
            <a:blip r:embed="rIdImgPng">
              <a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">
                <asvg:svgBlip r:embed="rIdImgSvg"/>
              </a:ext></a:extLst>
            </a:blip>
            <a:stretch><a:fillRect/></a:stretch>
          </pic:blipFill>
          …
        </pic:pic>
      </a:graphicData></a:graphic>
    </wp:inline>
  </w:drawing>
</w:r>
```

The SVG part is the primary picture for Word 2016 and later; the PNG part is
the fallback for every other reader.

### 4.2 Display paragraph, unnumbered

A new paragraph with `<w:jc w:val="center"/>` holds the same picture run with
no `w:position` (the picture is not lowered).

### 4.3 Display paragraph, numbered

The paragraph carries centre and right tab stops (default 4 680 and 9 360
twips for a 6.5-inch text column, recomputed from the page margins by the Word
hosts) and the sequence:

`TAB` · picture run · `TAB` · prefix `(` · bookmark `meqnum_<id>` around
`SEQ Equation \* ARABIC` · suffix `)`.

The prefix and suffix come from the template `({n})`; the bookmark name is
derived from the equation id (`eq_` and hyphens removed, 40 characters at most).

## 5. Flat OPC (`WordOpenXML`)

`formularly_word.flatopc.build_flat_opc()` emits a complete Flat OPC package
for one equation: `/_rels/.rels`, `/word/document.xml`,
`/word/_rels/document.xml.rels`, `/word/media/formularly_<id>.png` and
`/word/media/formularly_<id>.svg` (base64 encoded).

`parse_flat_opc()` reads packages from `Range.WordOpenXML` or from disk;
`extract_pictures()` recovers the picture bytes, dimensions, baseline position,
alternative text and embedded payload; `validate_flat_opc()` reports missing
parts, unresolved relationships, duplicate relationship ids, missing `wp:docPr`
or extent, missing picture references and invalid media references.

## 6. Local automation service

`formularly_word.service.AutomationService` implements the actions; the same
object is served over HTTP by `make_automation_server()` (loopback by default):

| Endpoint | Action | Purpose |
|---|---|---|
| `/api/automation/prepare` | `insert-inline`, `insert-display`, `insert-numbered` | render, embed the record and write files the host inserts |
| `/api/automation/resolve-selection` | `resolve-selection` | recover the record from `customXml`, `WordOpenXML` or a token |
| `/api/automation/to-omml` | `to-omml` | native Word equation XML for the explicit convert command |
| `/api/automation/stage` | `stage` | queue an edited equation for Word |
| `/api/automation/take` | `take` | pop the queued equation |
| `/api/automation/health` | `health` | identify the service |

Requests are JSON. Responses use a line-oriented manifest, which parses the
same way in VBA on Windows and macOS, in C# and in Python:

```
formularly-word/1
ok=1
action=insert-inline
id=0f0c…
rev=3
inline=1
display=0
numbered=0
alt_text=x squared … [eqe:v1:0f0c…#r3]
meta_xml=/path/meta.xml
svg=/path/equation.svg
png=/path/equation.png
payload_json=/path/payload.json
flatopc=/path/equation.flatopc.xml
session_dir=/path
width_pt=96.0
height_pt=35.0
baseline_pt=12.0
position_half_points=-24
```

Failures return `ok=0` and `error=<one line>`. Requesting JSON
(`?format=json` or `"response_format":"json"`) produces the same fields as a
JSON object. Pictures are written to files in a per-request folder; the PNG and
SVG already carry the record, and `meta_xml` is the `customXml` part text.

The renderer is the project's own picture engine: `equation_editor.eqpic`
when that module is present (sealed picture payload and exact measured
geometry), otherwise `equation_editor.eqrender` (`latex_to_omml` →
`render_omml`), so the vector artwork and geometry come from the layout engine. If
the renderer cannot be imported the service returns an explicit error rather
than a placeholder picture. The OMML converter is
`equation_editor.eqbridge.latex_simple.latex_to_omml`; a different converter
can be injected in `AutomationService(omml_converter=…)`.

Word hosts read two document variables:

- `Formularly.ServiceUrl` — base URL of the service (default
  `http://127.0.0.1:8000`);
- `Formularly.OpenMode` — `panel` (default) or `window`.

## 7. Word hosts

### 7.1 VBA template (Windows and Word for Mac)

`generated/vba/Formularly.bas` (standard module), `FormularlyEvents.cls`
(class module) and `FormularlyRibbon.xml` build the macro-enabled template
`Formularly.dotm`.

- Ribbon callbacks: `FormularlyInsertInline`, `FormularlyInsertDisplay`,
  `FormularlyInsertNumbered`, `FormularlyEditSelected`,
  `FormularlyReplaceSelected`, `FormularlyConvertToWordEquation`,
  `FormularlyFormatAll`, `FormularlyRenumber`, `FormularlyOpenEditor`.
- Shortcuts installed by `KeyBindings.Add`: Option+Command+I (inline),
  Option+Command+D (display), Option+Command+N (numbered),
  Option+Command+E (edit), Option+Command+R (replace).
- `FormularlyEvents.cls` declares `Public WithEvents App As Word.Application`
  and handles `App_WindowBeforeDoubleClick(ByVal Sel As Selection, Cancel As
  Boolean)`: when the selection is on a picture whose alternative text carries
  a Formularly anchor, `Cancel = True` and `FormularlyDoubleClickSelection`
  runs. On macOS it resolves the payload through
  `/api/automation/resolve-selection`, starts an editing session with
  `AppleScriptTask("FormularlyWord.applescript", "editSession", …)`
  (`POST /api/ole/sessions`, bearer token from `/api/handoff/session`), waits
  for **Update** or **Cancel** and, on Update, renders the returned payload
  through `/api/automation/prepare` and replaces the picture, alternative
  text and `customXml` part in place, keeping the picture box. On Windows the
  handler opens the stable link
  `formularly://equation/<id>?rev=<rev>&mode=<panel|window>`. The same stable
  link is used by `FormularlyEquationUrl` and the ribbon link command; the
  retired `formularly://edit?id=…` form is no longer generated.
- `FormularlyPasteEquationMacro` (and the **Paste Equation** ribbon command)
  reads the macOS pasteboard through
  `AppleScriptTask("FormularlyWord.applescript", "readClipboard", "")` and the
  companion `FormularlyClipboard.js` helper. A Formularly payload is inserted
  as an editable equation through `/api/automation/prepare`; any other
  clipboard content falls through to `Selection.Paste`. On macOS the template
  binds Command+V to this macro.
- Every ribbon command and the double-click handler first call
  `FormularlyRequireEditing`, which checks `Application.ActiveProtectedViewWindow`
  and shows a plain message telling the user to click **Enable Editing** in the
  yellow bar above the document. Word blocks embedded-object editing in
  Protected View for the equation objects of other editors as well; the command changes nothing
  while the guard reports Protected View.
- Insertion saves the prepared SVG/PNG paths to `InlineShapes.AddPicture`
  (SVG first, PNG fallback), then sets `LockAspectRatio = msoFalse`, width,
  height, alternative text, `Range.Font.Position = position_half_points / 2`,
  adds the `customXml` part (`CustomXMLParts.Add`) and records
  `Formularly.LastEquationId`.
- Display inserts start a paragraph when the cursor is inside text, then apply
  centre alignment or centre/right tab stops, the tab layout, bookmark and
  `SEQ Equation` field.
- Replacement captures the existing box (and for floating shapes `Left`,
  `Top`, width and height), inserts the new picture at the old range or anchor,
  restores geometry, deletes the old picture and refreshes metadata.
- Reading a selection writes the `customXml` part and `Range.WordOpenXML` to
  temporary files and calls the resolve endpoint; payloads arrive as files, so
  no JSON or XML parser is needed in VBA.
- HTTP uses `WinHttp.WinHttpRequest.5.1` on Windows. On macOS it calls
  `AppleScriptTask("FormularlyWord.applescript", "httpPostFile", url & "|" &
  bodyPath)`; temporary folders and URL launching use the `temporaryFolder` and
  `openURL` handlers of the same script.
- Text files are written and read as UTF-8 through the module's own encoder and
  decoder, so non-ASCII AST content survives on Windows code pages.

### 7.2 VSTO add-in (Windows)

`generated/vsto/` contains a Word VSTO add-in project:

| File | Contents |
|---|---|
| `ThisAddIn.cs` | startup/shutdown, `WindowBeforeDoubleClick` subscription, ribbon command bodies, WebView2 side panel, pane messages |
| `ThisAddIn.Designer.cs` | designer support declarations (`Application`, `CustomTaskPanes`, `Globals`) |
| `FormularlyRibbon.cs` | `IRibbonExtensibility` implementation and ribbon callbacks |
| `FormularlyObjects.cs` | object model operations (insert, display, replace, read, convert, format, renumber) |
| `FormularlyClient.cs` | HTTP client and manifest parser |
| `Ribbon.xml` | Office 2010 custom UI ribbon |
| `EquationEditorWordAddIn.csproj` | .NET Framework 4.8 VSTO project file |

The side panel hosts `office/word-addin/taskpane.html` in WebView2 and talks to
`ThisAddIn.HandlePaneMessage` with JSON strings
`{"type":"insert-inline|insert-display|insert-numbered|update-selected|open-mode|edit", …}`.
Ribbon callbacks delegate from `FormularlyRibbon` to `ThisAddIn`. The ribbon
callbacks, pane messages and double-click handler check
`Application.ActiveProtectedViewWindow` first and show the **Enable Editing**
message instead of changing the document. When the automation service is not
running, `FormularlyClient` returns a plain "Formularly is not reachable at
<address>. Start the local automation service and try again; the document was
not changed." message instead of a raw socket error.

### 7.3 macOS hook

`generated/mac/FormularlyWord.applescript` and
`generated/mac/FormularlyPowerPoint.applescript` have two jobs:

- installed in `~/Library/Application Scripts/com.microsoft.Word/` and
  `~/Library/Application Scripts/com.microsoft.Powerpoint/` respectively, they
  provide the `httpPostFile`, `temporaryFolder`, `openURL`, `editSession` and
  `readClipboard` handlers used by VBA through `AppleScriptTask`. `editSession`
  reads the payload file, obtains the bearer token from `/api/handoff/session`,
  posts to `/api/ole/sessions?format=manifest`, opens the returned
  `window_url`, polls `/api/ole/sessions/<id>/result?format=manifest` until
  Update or Cancel and returns the manifest (including `payload_json` when the
  equation changed). `readClipboard` calls `FormularlyClipboard.js` with
  `osascript -l JavaScript`; the helper reads `org.formularly.equation`,
  `public.png` and `public.svg-image` from the general pasteboard and writes
  the payload/picture files plus a manifest;
- run from Script Editor, a Script Menu item or as an applet, the scripts
  accept `formularly://` URLs and equation payload files, stage the payload
  through `POST /api/automation/stage` and, for Word, activate the application
  and send the template shortcut (Option+Command+letter) through System Events
  after a staged insert.

Word 2016 and later for Mac removed external `do Visual Basic` and
`run VB macro` execution, so the hooks never rely on them; the in-process VBA
templates remain the primary automation path and the scripts stage, edit and
read the pasteboard. System Events requires Accessibility permission, and the
script says so in plain words if permission is missing. A PowerPoint hook has
the same `AppleScriptTask` handlers and host tag; it does not try to invoke a
template shortcut because PowerPoint has no macro key-binding API.

## 8. Save/reopen and copy/paste

- Saving in Word preserves the `customXml` part, the alternative text and both
  media parts. Reopening and double-clicking resolves the same record and
  revision; the service reconciles stored and embedded copies by id, revision
  and AST hash.
- Copying and pasting a picture alone keeps the record in the PNG/SVG media
  metadata; the paste target's `WordOpenXML` resolves it even when the
  `customXml` part did not travel.
- Documents written with the legacy `meq:` tag prefix or the
  `urn:openmath:eq:1` store are read without migration. Replacing or converting
  an equation removes its per-equation part; the shared legacy store is left for
  document-level reconciliation because it may hold other equations.
- Equation identity is a UUID; copied equations keep their id in the picture
  anchor and the per-equation `customXml` namespace. Copying whole equations
  within a document produces two anchors with the same id; document-level
  reconciliation (renumbering, rekeying) belongs to the document services layer.

## 9. Running the toolkit

1. The package lives at `equation_editor/formularly_word` in this repository.
2. The installed native application serves the automation endpoints itself;
   the Python service can also be run from the repository root with
   `python -m equation_editor.formularly_word serve --port 8000` as an optional
   development host.
3. Emit the host sources with
   `python -m equation_editor.formularly_word emit --out integrations/word-automation/generated`
   and check them with `python -m equation_editor.formularly_word check --dir integrations/word-automation/generated`.
4. Build `Formularly.dotm` from `generated/vba/` (import both modules, attach
   `FormularlyRibbon.xml` as the Office 2010 Custom UI part, place in the Word
   Startup folder) or open `generated/vsto/` in Visual Studio as a Word VSTO
   add-in.
5. On macOS install the hooks with
   `packaging/macos/install-office.sh --app /Applications/Formularly.app`
   (or copy `FormularlyWord.applescript` and `FormularlyClipboard.js` to
   `~/Library/Application Scripts/com.microsoft.Word/`, and
   `FormularlyPowerPoint.applescript` and `FormularlyClipboard.js` to
   `~/Library/Application Scripts/com.microsoft.Powerpoint/`). Import
   `powerpoint-mac/FormularlyPowerPoint.bas`,
   `FormularlyPowerPointEvents.cls` and the ribbon XML into a `.ppam` add-in
   loaded from **Tools > PowerPoint Add-ins**.

An editor panel or script stages an equation by POSTing to
`/api/automation/stage`
(`{"protocol":"formularly-word/1","action":"stage","host":"word","slot":"default","payload":{…}}`).
There is no "Send to Word" button in the native editor; staging is done through
this HTTP endpoint (or directly in the VSTO pane's message channel). The Word
commands take the staged equation.

## 10. Verification

Automated checks (run from the repository root):

```
python3 -m pytest tests/suites/formularly_word -q
python3 -m equation_editor.formularly_word check --dir integrations/word-automation/generated
```

The suite covers the payload record (canonical JSON/hash, validation, XML
parts, legacy store, alternative text, token, PNG/SVG carriers), Flat OPC
build/read/validation, every service action over HTTP and in-process, the mock
Word host flows (inline/display/numbered insertion, selection reading from
`customXml`/`WordOpenXML`/token, double-click open mode, in-place replacement,
explicit conversion, format all, renumber), generator validators including
fault injection (including the Protected View guard and the Enable Editing
message in VBA and VSTO), the emitted tree byte-for-byte, and a render pass
through the project's picture renderer (`equation_editor.eqpic` when present,
otherwise `equation_editor.eqrender`) plus OMML conversion through
`equation_editor.eqbridge.latex_simple` when those modules are importable.

Not run on a Mac: compiling the VSTO project, loading the VBA
template in real Word for Windows or Word for Mac, running the AppleScript or
PowerPoint add-in in Office for Mac, and clicking equations in Microsoft 365.
The generated VBA, PowerPoint and AppleScript sources are checked by the
source validators and the emitted-tree comparison; the native automation and
editing-session endpoints (including the `?format=manifest` responses and the
macOS pasteboard flavour builder) are covered by Rust tests. The manual
checklist in `generated/vsto/README.md`, `generated/vba/README.md` and
`generated/mac/README.md` lists the actions to confirm on the hosts.
