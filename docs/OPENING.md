# Opening Formularly equation objects

This note describes how a Formularly equation inside a Word or PowerPoint document, or in a link, opens in Formularly 0.4.1.0 on every supported system, and what each piece of the implementation guarantees.

## 1. Principles

1. **One identity per equation.** Every equation object carries an id, a revision and optionally a document reference. The id is the same in the embedded object, the picture metadata, the package custom XML, the add-in tags and every link.
2. **Formularly is the only editor.** Clicking or double-clicking never hands the equation to Word's or PowerPoint's own equation editor. On Windows desktop the host activates Formularly's OLE class through a real out-of-process OLE server (`formularly.exe /Embedding`); on the other systems the add-in pane or a `formularly://` link calls Formularly's local service. The picture the document stores is drawn by Formularly and printed by any reader.
3. **One dispatcher, many entry points.** A `formularly://` URL, an OLE verb, an add-in selection, a `.eqe` file and the desktop command line all feed the same dispatcher: verify, forward to the running instance, or start the app with the request pending.
4. **Opening mode is user choice.** The editor appears either as a pane beside the document (`panel`) or as a separate window (`window`). The mode is persisted per user and travels inside each open token.
5. **Works without a desktop shell.** Word and PowerPoint for the web, and Linux desktops, use the same HTTP endpoints and tokens, with the token in the URL fragment rather than a custom scheme.

## 2. Equation identity and anchors

Each equation object exposes:

| Field | Meaning |
|---|---|
| `id` | Stable identifier: `eq_` plus 12 Crockford base32 characters, or a UUID in documents written by the Office add-in (`office/shared/equation-meta.js`). Both are accepted: `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$`, no `..`. |
| `rev` | Non-negative revision counter, bumped on each save. |
| `doc` | Optional document reference (file path, document id or URL), at most 1024 characters. |

Anchors in a document, in order of preference:

1. **Embedded OLE object** — `word/embeddings/eqe_<id>.bin` or `ppt/embeddings/eqe_<id>.bin` (or `oleObjectN.bin` written by Office), root CLSID `{14209B92-0A1B-571E-AF61-84383679BB38}`, `\x01CompObj` ProgID `Formularly.Equation`, and the `Formularly Equation` stream holding the lossless canonical JSON (AST, metadata and revision). Next to it is Formularly's own vector picture (`word/media/eqe_<id>.emf` or `.wmf`, with SVG/PNG carriers): a WMF or EMF whose comment record holds the baseline in 1/16 pt and a copy of the payload.
2. **Picture payload** — SVG `<metadata id="formularly-equation">`, PNG `iTXt formularly.equation` / `tEXt formularly.metrics`, plus alt text `Formularly equation <id>`.
3. **Package custom XML** — `customXml/itemN.xml` record keyed by `id` with `rev` and the AST (`urn:formularly:equation:1`).
4. **Link or marker** — a hyperlink `formularly://open?token=...`, a stable marker `formularly://equation/<id>?doc=...&rev=...&mode=...`, or the compact tag/alt-text marker `formularly:eq:<id>`.

The id is what a click resolves. The other anchors exist so the equation survives Word/PowerPoint rewrites, copy/paste, and files opened on another machine.

## 3. Flows per host

### 3.1 Word desktop on Windows

* **Double-click on an embedded object.** Word reads the object's CLSID, looks up `CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}` in `HKCU\Software\Classes` or `HKLM\Software\Classes` for a machine-wide install, in both the native view and its `WOW6432Node` view, reads the default value of its `LocalServer32` subkey (the quoted path of `formularly.exe`), and invokes the primary verb from `Verb\0` (`&Open,0,2`). Windows COM starts Formularly as an out-of-process server: the executable receives `/Embedding` on its command line, registers its class factory for the CLSID with `CoRegisterClassObject`, and performs the OLE data exchange (section 4). Formularly reads the equation from the object's storage, opens the panel or window per the saved mode, and writes back the updated payload and picture when the equation is saved. Office bitness does not matter: an out-of-process EXE server works with 32-bit and 64-bit Office alike.
* **Hyperlink or marker.** A picture can carry a hyperlink to `formularly://open?token=...` or `formularly://equation/<id>...`. Windows launches the registered URL handler, `formularly.exe --open-url "%1"`, which validates the link and forwards it over the single-instance socket.
* **Add-in selection.** The Word add-in pane reads the selected object's payload, alt text or the custom XML part, and calls `POST /api/open/launch` with the equation id and payload. The local service forwards to the running instance or returns a `webUrl` for the pane to open.
* **Stored object file.** `shell\open\command` on the ProgID and the `.eqe` file association pass a file path to `formularly.exe --open-object "%1"` or `formularly.exe "%1"`; the shell reads the JSON and opens it through the same token flow.

### 3.2 PowerPoint desktop on Windows

The object layout, OLE class and registry entries are identical to Word. PowerPoint stores a `p:graphicFrame` whose `a:graphicData` has URI `http://schemas.openxmlformats.org/presentationml/2006/ole` and whose `mc:AlternateContent` carries `p:oleObj progId="Formularly.Equation"` with `<p:embed/>` and a `p:pic` fallback (the same EMF/WMF picture). Double-clicking the frame activates the same OLE class and verb, so Formularly opens with that equation and returns the updated data and picture. A shape hyperlink or alt-text marker resolves through the protocol handler; the add-in pane uses `/api/open/launch` and updates the selected equation in place through the local service, preserving its position, size, z-order and relationship ids.

### 3.3 macOS (Apple Silicon and Intel)

macOS has no registry and Word for Mac does not host third-party OLE servers. The application bundle covers both systems with the same universal build (`arm64` + `x86_64`), and the bundle's `Info.plist` declares:

* `CFBundleURLTypes` with scheme `formularly` and role `Viewer`;
* `CFBundleDocumentTypes` for `com.formularly.equation` with role `Editor` and the default-handler rank;
* `UTExportedTypeDeclarations` for `com.formularly.equation`, conforming to `public.data` and `public.json`, with extensions `eqe`, `fqeq` and MIME type `application/vnd.formularly.equation+json`, and for `org.formularly.equation`, the clipboard payload type;
* `LSMultipleInstancesProhibited = true`.

Opening paths:

* **Command-click on a hyperlink or marker** — LaunchServices starts or focuses the app and delivers a `kAEGetURL`/`application(_:open:)` event. `OpenURLHandler.swift` checks the `formularly` scheme and forwards the URL to the bundled `formularly-open` auxiliary executable, which validates the token and talks to the running instance over its per-user Unix socket.
* **Add-in or AppleScript/VBA helper** — the Word/PowerPoint add-in pane reads the selected equation's payload from the picture or object and calls the local service. On macOS the pane requests a 300 dpi PNG picture carrier (`iTXt formularly.equation` + `tEXt formularly.metrics`) so the payload travels with the picture; **Open in Formularly** or a `formularly://equation/<id>?doc=…&rev=…` hyperlink resolves the equation id through `/api/open/resolve` and `/api/open/request` (no token needed in the link), and **Load equation at cursor** / **Update** use the pane routes.
* **Double-click in Word for Mac or PowerPoint for Mac** — the generated VBA templates/add-in handle `Application.WindowBeforeDoubleClick` for Formularly equation pictures. They cancel the host's own double-click action, recover the lossless record through `/api/automation/resolve-selection` (document or presentation `customXml` part, with the alternative-text anchor for the identity), start an editing session with `POST /api/ole/sessions` using the bearer token from `/api/handoff/session`, open the editor address returned in `window_url` and wait for the result. The `FormularlyWord.applescript` and `FormularlyPowerPoint.applescript` hooks perform the HTTP calls with `curl` inside `AppleScriptTask` and return the line-oriented manifest; on **Update** the returned payload is rendered through `/api/automation/prepare` and the picture, alternative text and `customXml` part are replaced in place, preserving the picture box (and position for floating shapes). On **Cancel** or no change the document is left untouched.
* **Copy and paste on macOS** — `POST /api/clipboard/copy` writes the payload under `org.formularly.equation` together with `public.png` (payload in `iTXt`), `public.svg-image` (payload in `<metadata>`), `public.tiff`, HTML, RTF, plain text and LaTeX to the general pasteboard. `FormularlyClipboard.js` reads the custom type back for the Word paste command (Command+V is routed to the macro, which falls back to the normal paste when no Formularly payload is present) and the PowerPoint **Paste Equation** command.
* **`.eqe`/`.fqeq` files** — `AppDelegate.application(_:openFile:)` forwards the path to `formularly-open open-file <path>`. While Formularly runs, macOS hands documents and links to its window program instead, which passes them to `formularly-bin open`.
* **Script wrapper** — `FormularlyURLHandler.applescript` implements `on open location` and `on open` and calls the same helper.

### 3.4 Word and PowerPoint for the web (any system, including Linux)

Custom URL schemes are not available in the browser host and a browser cannot start an external program from a double-click on a picture, so the add-in pane is the entry point:

1. **Word for the web.** Word for the web does not embed OLE objects. The Word pane inserts the high-DPI PNG picture carrier (`POST /api/export/png`) with `Range.insertInlinePictureFromBase64` (WordApi 1.2), sets the picture alt text to `Formularly equation <id> rev <n>` and the title to `Formularly equation`, centres the display paragraph through `InlinePicture.paragraph.alignment` when available, and writes the full AST, LaTeX, revision and display flag to a document custom XML part in namespace `urn:eqe:equation:v1:<id>` (WordApi 1.4). The PNG contains the canonical payload in `iTXt formularly.equation` and the metrics in `tEXt formularly.metrics`. The picture is Formularly's own drawing; no OMML and no content control are written. The equation remains readable and printable in any browser without the add-in.
2. **Reading and updating in Word for the web.** **Load equation at cursor** reads the equation id from the selection OOXML alt text (`wp:docPr descr`, VML `o:title` or an `[eqe:v1:<id>#r<n>]` anchor) and restores the payload from the custom XML part, from the native `<feq:equations>` store in documents written by the export pipeline, or by decoding the payload chunk of a selected PNG inline picture (`InlinePicture.getBase64ImageSrc`) when alt text is missing. **Update in place** sends the same id and the next revision to `/api/export/png` (the service reports the identity in `X-Equation-Id` and `X-Equation-Rev` and the payload chunk carries it as well), replaces the selected picture, updates the alt text and writes the new revision to the same custom XML part. A copy of the equation picture carries the payload and alt text, but Word duplicates the identity on paste; the packaged tools can re-key duplicate equations.
3. **PowerPoint for the web.** The PowerPoint pane inserts a one-slide own-equation deck (`POST /api/export/pptx`) with `Presentation.insertSlidesFromBase64` (PowerPointApi 1.2). When `Presentation.getSelectedSlides` is available (PowerPointApi 1.6) the slide is inserted after the selected slide; otherwise Office.js inserts it at the beginning. The slide holds the `p:graphicFrame`/`p:oleObj progId="Formularly.Equation"` frame, `p:pic` fallback and `ppt/embeddings` object; the native writer also emits the `ppt/tags/tagN.xml` part with `FEQ_ID`, `FEQ_REV`, `FEQ_HASH` and `FEQ_KIND`, referenced from the frame. Where PowerPointApi 1.7 is available, the pane stores the AST, LaTeX and revision in a presentation custom XML part in namespace `urn:eqe:equation:v1:<id>`; **Attach JSON metadata to selected shape** writes the shape custom XML part and mirrors the presentation part, bumping the revision for an existing equation id. **Load metadata from selected shape** reads the id and revision from the shape tags or shape name and the payload from the shape custom XML part, then the presentation custom XML part. On a host without PowerPointApi 1.7 the pane can read the id and revision from tags but cannot store the AST; it says so instead of pretending the metadata was written.
4. **Opening in Formularly and tokens.** The pane reads the payload and calls `POST /api/open/request` (or `/api/open/launch`) on the local Formularly service with the equation id, document reference, revision and the payload it read from the document. The service returns a signed single-use token, a `formularly://` URL and a web URL of the form `https://<host>:<port>/#open=<token>`. For `panel`, the pane loads the payload in its own editor view, reports it at `POST /api/open/active`, and shows the same revision/hash. For `window`, it opens `webUrl` in a separate browser window (or asks the local service to launch it, using `Office.context.ui.openBrowserWindow` where OpenBrowserWindowApi 1.1 exists). The browser app consumes the token at `POST /api/open/consume`, loads the payload and reports active. The token lives in the URL fragment (`#open=...`), never in the query string, so it is not sent to servers in request lines, and the app removes it from the address bar after consuming it.
5. **Saving and the PowerPoint limit.** Saving in Word writes the new AST, revision, PNG picture, alt text and custom XML back to the document through the add-in APIs and the local service's export endpoint. PowerPoint has no shape-level `getOoxml`/`insertOoxml` Office.js API and no in-place shape replacement, so the PowerPoint pane updates metadata on a selected shape and inserts an edited equation as a new slide; the local package writer (`formularly update deck.pptx --id ID --latex TEX`) or the Windows desktop OLE path applies an in-place equation update. For an owned editing session the pane can `POST /api/ole/sessions` with the equation's LaTeX, AST or payload and no directory; the service creates a private session folder, exposes the current equation and result at `GET /api/ole/sessions/{id}/result`, keeps completed sessions readable and removes the folder on `DELETE /api/ole/sessions/{id}`.

Word and PowerPoint for the web have not been run in a real Microsoft 365 web session in this build; the pane logic, local service exports and mock-host browser checks are local evidence only, and the real-host steps are in [TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md).

### 3.5 Linux desktop

Linux desktops have no Word or PowerPoint; the web path above is the Office route. For links and equation files opened from a browser or file manager, the Linux installer registers:

* `formularly-url-handler.desktop` (`NoDisplay=true`, `Exec=<exe> open %u`, `MimeType=x-scheme-handler/formularly;application/vnd.formularly.equation+json;`);
* `formularly.desktop` (visible application entry);
* `formularly.xml` shared-mime-info definition for `application/vnd.formularly.equation+json` with globs `*.eqe`, `*.fqeq`.

It then runs `update-desktop-database`, `update-mime-database` and `xdg-mime default formularly-url-handler.desktop ...`. The handler command is the same `formularly open <url>` dispatcher.

### 3.6 Opening modes

| Mode | Presentation | Where it is rendered |
|---|---|---|
| `panel` | Editor beside the document | Word/PowerPoint add-in pane, desktop side panel or embedded WebView; the browser app in a split window |
| `window` | Separate Formularly window, like a stand-alone editor | Desktop window, or a browser window opened at `webUrl` |

The setting is stored in `settings.json` under the per-user configuration folder. `POST /api/open/mode` changes it and `GET /api/open/mode` reads it. `reuseInstance` (default `true`) decides whether an open request focuses and reuses the running window; set it to `false` to let each open start a new window instead. `/api/open/request` resolves `mode: "auto"` (or an omitted mode) to the saved value once, and the minted token carries the concrete mode so a later setting change does not move an already-issued request. The editor records the mode it actually used in `/api/open/active` and in `document.documentElement.dataset.formularlyOpenMode`.

## 4. The OLE server

The Windows out-of-process server lives in `native/crates/formularly-ole/src/win` (compiled only for Windows; the rest of the crate is the portable compound-file reader/writer, and a stub keeps the workspace building on the other systems).

**Start-up and class registration.** When Word or PowerPoint starts the server, the command line contains `/Embedding`. The server initialises COM (`CoInitializeEx`), builds a class factory for CLSID `{14209B92-0A1B-571E-AF61-84383679BB38}` and registers it with `CoRegisterClassObject(CLSID, factory, CLSCTX_LOCAL_SERVER, REGCLS_MULTIPLEUSE | REGCLS_EXTENDED, &cookie)`, then runs the COM message loop until the last object is released. `IClassFactory::CreateInstance` creates the equation object and `IClassFactory::LockServer` keeps the server alive while the host holds it.

**The equation object** implements the interfaces Office calls:

| Interface | Behaviour |
|---|---|
| `IOleObject` | `SetClientSite`/`GetClientSite`, `SetHostNames`, `DoVerb` (verb 0 `Open` and verb 1 `Edit` load the equation from the storage and show Formularly in the panel or window; `Hide`/`Close` end the edit), `GetExtent`/`SetExtent` in HIMETRIC (0.01 mm; `SetExtent` updates the stored picture size), `EnumVerbs` (Open, Edit), `GetMiscStatus`, `SetColorScheme` |
| `IDataObject` | `GetData`, `GetDataHere`, `QueryGetData` and `EnumFormatEtc` for `CF_METAFILEPICT` (the vector picture the host draws), the registered clipboard format `Formularly Equation` (the canonical payload bytes) and `CF_UNICODETEXT` (the LaTeX/linear text); `SetData` accepts an updated payload or picture (for example from an automation command) and marks the object dirty |
| `IPersistStorage` | `GetClassID`, `IsDirty`, `InitNew`, `Load` (reads the `Formularly Equation` and `Formularly Preview` streams), `Save`/`SaveCompleted` (writes the updated canonical payload, the bumped revision and the new preview), `HandsOffStorage` |

**The edit cycle.** `IPersistStorage::Load` receives the compound file of the clicked equation (the same streams described in [FILE-FORMAT.md](FILE-FORMAT.md)). The server parses the `Formularly Equation` payload, opens the editor in the saved `panel` or `window` mode, and shows that equation. When the user saves, the server writes the new canonical JSON, bumps `rev`, updates `render` and writes `Formularly Preview`; it builds the new EMF/WMF picture, stores it in the preview stream and returns it as `CF_METAFILEPICT` (and through the storage), then tells the client through `IOleClientSite::SaveObject` and the advise sink (`IAdviseSink::OnDataChange`/`OnSave`) so Word or PowerPoint replaces the picture and the stored object. Closing the editor releases the object; when the last object is released the server revokes its class object with `CoRevokeClassObject` and exits.

**What the registration must provide.** COM only reaches the server when the registry uses subkeys with default values (section 7): `LocalServer32`, `ProgID`, `InProcHandler32`, `Verb\0`, `Verb\1` under `CLSID\{14209B92-…}`, and `CLSID` under `Formularly.Equation`. `InProcHandler32 = ole32.dll` lets the host draw the cached picture without starting the server; the server only starts on the verb (double-click) or a data request that needs it.

## 5. Open tokens

### 5.1 Wire format

```
fq1.<base64url(canonical JSON payload)>.<base64url(HMAC-SHA256)>
```

The signing input is the ASCII bytes of `fq1.<payload>`; the signature is 32 bytes, base64url without padding. Base64url decoding is canonical: padding characters, non-alphabet characters and non-minimal encodings are rejected.

Payload fields:

| Key | Type | Notes |
|---|---|---|
| `v` | integer | Token version, `1`. |
| `id` | string | Equation id; validated as above. |
| `doc` | string, optional | Document path/id/URL; no control characters; at most 1024 bytes. |
| `rev` | integer, optional | `0 .. 1_000_000_000`. |
| `mode` | string | `panel` or `window` (minted tokens never carry `auto`). |
| `host` | string | Lower-case tag such as `word`, `powerpoint`, `web`, `app`, `cli`, `other` (`^[a-z][a-z0-9_-]{0,31}$`). |
| `act` | string | `open` or `edit`. |
| `iat` | integer | Unix seconds. |
| `exp` | integer, optional | Unix seconds; must be greater than `iat`. |
| `nonce` | string | 8–64 characters of `[A-Za-z0-9_-]`; 96 random bits from a CSPRNG. |

Unknown payload keys are rejected even when correctly signed, so the format cannot silently grow fields that older verifiers ignore.

### 5.2 Keys

The signing key is 32 random bytes in `open-token.key` (mode `0600`) inside the per-user configuration folder:

| System | Folder |
|---|---|
| Windows | `%APPDATA%\Formularly` |
| macOS | `~/Library/Application Support/Formularly` |
| Linux/other | `$XDG_CONFIG_HOME/formularly` or `~/.config/formularly` |

`FORMULARLY_CONFIG_DIR` overrides the folder (used by tests and portable installs). Key files may be raw 32 bytes, 64 hex characters or base64url. Verification accepts tokens signed with a rotated previous key while new tokens are signed with the current key. Missing key files are created atomically with `O_CREAT | O_EXCL` and user-only permissions; a damaged key file is an error, not a silent re-generation.

### 5.3 Validity and single use

* Expired tokens fail with code `expired` (HTTP 410). Tokens issued more than 300 seconds in the future fail with `not_yet_valid` (clock skew allowance).
* A token may be consumed once. The replay guard keeps `{nonce: expiry}` in `consumed-<user>.json` in the runtime folder, prunes entries older than their expiry plus 60 seconds, and serialises updates with a file lock. A restart of the local service therefore still rejects a replayed link.
* Cancelling a pending request (`POST /api/open/cancel`) also marks its nonce spent, so a cancelled link cannot be used afterwards.
* A link is not embedded in a document permanently: documents store markers or the OLE class, and a fresh token is minted per click. Tokens may appear in browser history briefly; the app strips them from the address bar after consumption.

### 5.4 Payload handling

The AST/metadata payload is JSON, at most 1 MiB, and never part of the token. It can travel in two ways:

* inside the `/api/open/request` or `/api/open/launch` JSON body when the add-in or desktop shell read it from the document; the broker holds it in memory and returns it on the single successful consume;
* in the pending queue file (`pending-<user>.json`, mode `0600`) for cold-start launches (`launch`, CLI `open`), so a service restart between the click and the editor load does not lose it.

If no payload is supplied, the editor resolves the equation from the document using `doc` and `id` through the document reader.

## 6. Links and markers

| Form | Example | Use |
|---|---|---|
| Protocol token link | `formularly://open?token=fq1...` | OS handler, hyperlinks, clipboard text |
| Protocol id link | `formularly://equation/eq_ABC123DEF456?doc=...&rev=2&mode=panel` | Stable marker in documents and shortcuts |
| Open with id | `formularly://open?id=eq_ABC123DEF456&rev=2` | Same as above, alternative spelling |
| Web deep link | `https://localhost:8443/#open=fq1...` or `...?open=fq1...` | Word/PowerPoint for the web, browser app |
| Alt text | `Formularly equation eq_ABC123DEF456` | Picture alt text (read by the add-in) |
| Tag marker | `formularly:eq:eq_ABC123DEF456` | Shape/content-control tags (legacy) |

Parsing rules:

* Length at most 4096 characters; control characters rejected.
* Only `formularly:` and `http(s):` schemes are accepted; `javascript:`, `file:`, `data:` and others fail with `unsupported_scheme`.
* Credentials in URLs (`user:pass@host`) are rejected.
* Query parameters are an allow-list; duplicates and unknown keys are rejected. A token link may not also carry `id`, `doc`, `rev` or `mode`.
* `doc` values are percent-decoded and then validated (no control characters, at most 1024 characters); `rev` must be an integer; `mode` must be `panel`, `window` or `auto`.
* Web links must be absolute http(s); with `local_web=True` (used by the command line for deep links) the host must be `localhost`, `127.0.0.1`, `::1` or `*.localhost`.
* `extract_links(text)` and `extract_equation_ids(text)` recognise links and markers embedded in other text (for clipboard and add-in payloads).

## 7. Windows registration

`scripts/windows/install.ps1` (with `common.ps1`) writes the registration under `HKEY_CURRENT_USER` for the default per-user install, so no elevation is needed; `-MachineWide` writes it under `HKEY_LOCAL_MACHINE` with the program in `%ProgramFiles%\Formularly`, which is the layout Windows' COM service starts for Word and PowerPoint started from the Start menu, and removes a legacy per-user registration. Every entry below is the **default value of a subkey** (`(default)`) unless it says `(value)`; Windows COM and Explorer read `LocalServer32`, `ProgID`, `VersionIndependentProgID`, `InProcHandler32`, `Verb\n`, `AuxUserType\n`, `Protocol\StdFileEditing\Server`, `shell\open\command` and the ProgID's `CLSID` only from a subkey's default value. Writing them as named values on the parent key leaves the class without a server.

| Key (below `HKEY_CURRENT_USER`) | Data | Purpose |
|---|---|---|
| `Software\Classes\Formularly.Equation` | default `Formularly Equation` | Version-independent ProgID |
| `…\Formularly.Equation\CLSID` | default `{14209B92-0A1B-571E-AF61-84383679BB38}` | ProgID → class identifier |
| `…\Formularly.Equation\Insertable` | default `` | Shows in Word's Insert > Object list |
| `…\Formularly.Equation\DefaultIcon` | default `"<exe>",0` | Icon |
| `…\Formularly.Equation\Protocol\StdFileEditing\Server` | default `"<exe>"` | OLE editing protocol server |
| `…\Formularly.Equation\Protocol\StdFileEditing\Verb\0` | default `Edit` | Edit verb |
| `…\Formularly.Equation\Protocol\StdFileEditing\RequestDataFormats` | default `Formularly JSON,PNG,SVG,CF_METAFILEPICT` | Formats the server requests |
| `…\Formularly.Equation\Protocol\StdFileEditing\SetDataFormats` | default `Formularly JSON,Native` | Formats the server accepts |
| `…\Formularly.Equation\shell\open\command` | default `"<exe>" --open-object "%1"` | Shell open of a stored object |
| `Software\Classes\Formularly.Equation.1` | default `Formularly Equation` | Versioned ProgID |
| `…\Formularly.Equation.1\CLSID` | default `{14209B92-0A1B-571E-AF61-84383679BB38}` | Versioned ProgID → class identifier |
| `Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}` | default `Formularly Equation` | Class name |
| `…\CLSID\{14209B92-…}\ProgID` | default `Formularly.Equation` | COM ProgID |
| `…\CLSID\{14209B92-…}\VersionIndependentProgID` | default `Formularly.Equation` | Version-independent ProgID |
| `…\CLSID\{14209B92-…}\LocalServer32` | default `"<exe>"` | Out-of-process OLE server (COM appends `/Embedding`) |
| `…\CLSID\{14209B92-…}\InProcHandler32` | default `ole32.dll` | Default handler draws the cached picture |
| `…\CLSID\{14209B92-…}\Verb\0` | default `&Open,0,2` | Primary verb (double-click) |
| `…\CLSID\{14209B92-…}\Verb\1` | default `&Edit,0,2` | Edit verb |
| `…\CLSID\{14209B92-…}\AuxUserType\2` | default `Equation` | Short name |
| `…\CLSID\{14209B92-…}\AuxUserType\3` | default `Formularly 0.4.1.0 Equation` | Long name |
| `…\CLSID\{14209B92-…}\DataFormats\GetSet\0..5` | defaults `Formularly JSON`, `PNG`, `SVG`, `CF_METAFILEPICT`, `MathML`, `TeX Input Language` | Clipboard formats |
| `…\CLSID\{14209B92-…}\MiscStatus` | value `0` | Misc status flags |
| `Software\Classes\formularly` | default `URL:Formularly Equation Protocol`; value `URL Protocol` = ``; `DefaultIcon` | URL scheme |
| `…\formularly\shell\open\command` | default `"<exe>" --open-url "%1"` | URL handler |
| `Software\Classes\.eqe` | default `Formularly.EquationFile` | Equation file extension |
| `Software\Classes\Formularly.EquationFile` | default `Formularly Equation`; `FriendlyTypeName`; `DefaultIcon` | Equation file type |
| `…\Formularly.EquationFile\shell\open\command` | default `"<exe>" "%1"` | Open `.eqe` files |
| `Software\Formularly\Capabilities` | `ApplicationName`, `ApplicationDescription`, `ApplicationVersion` | Default Programs entry |
| `Software\Formularly\Capabilities\FileAssociations` | `.eqe` = `Formularly.EquationFile` | Default Programs file mapping |
| `Software\Formularly\Capabilities\UrlAssociations` | `formularly` = `formularly` | Default Programs URL mapping |
| `Software\RegisteredApplications` | value `Formularly` = `Software\Formularly\Capabilities` | Registers capabilities |

The CLSID is deterministic: uppercase UUID version 5 of `https://formularly.app/clsid/Formularly.Equation` in the URL namespace, so the embedded object writer and the registry agree without sharing state. Uninstall deletes the keys above and removes only the `Formularly` value from `Software\RegisteredApplications`.

`install.ps1` writes the keys, checks its work by reading back the subkey default values (`reg query … /ve`), and fails loudly when an entry is missing. `-DryRun` prints what it would write and creates no key, folder, environment or process and downloads nothing. `verify.ps1` performs the same read-back at any time; `-SkipRegistry` leaves the registry unread and `-RegistrySnapshot FILE` compares the expected values against a JSON snapshot instead of the live registry. `uninstall.ps1` checks that the installation folder holds `formularly.exe` and `scripts\windows` before deleting it and refuses any other folder, source checkout, link, filesystem root or shared folder.

## 8. macOS registration

The bundle generator produces:

* `Info.plist` — complete bundle plist with the URL scheme, the `com.formularly.equation` file UTI, the `org.formularly.equation` clipboard payload UTI, document type, minimum system version 11.0, `LSMultipleInstancesProhibited`, high resolution support; `merge_info_plist(existing)` adds these declarations to an existing bundle plist without duplicating entries or mutating the input.
* `OpenURLHandler.swift` — installs the `kInternetEventClass`/`kAEGetURL` Apple event handler, checks the `formularly` scheme and a 4096-character limit, and invokes the bundled `formularly-open` helper with `open <url>` or `open-file <path>`.
* `FormularlyURLHandler.applescript` — `on open location theURL` and `on open theFiles` equivalent for script wrappers.
* `register-macos.sh` — lints `Info.plist` with `plutil` and registers the bundle with `lsregister -f`.
* `packaging/macos/install-office.sh` — copies the generated AppleScript and clipboard helpers from the bundle into `~/Library/Application Scripts/com.microsoft.Word/` and `~/Library/Application Scripts/com.microsoft.Powerpoint/`, and the VBA project sources into `~/Library/Application Support/Formularly/Office/`; a `Formularly.dotm` or `FormularlyPowerPoint.ppam` placed beside the resources is copied into the Word Startup or PowerPoint Add-Ins folder. `--dry-run` prints the targets.

## 9. Linux registration

Generated files:

* `formularly-url-handler.desktop` — scheme and MIME handler, `NoDisplay=true`.
* `formularly.desktop` — application menu entry.
* `formularly.xml` — shared-mime-info definition for `application/vnd.formularly.equation+json` (`*.eqe`, `*.fqeq`, magic match `equation-editor` in the first 256 bytes).
* `packaging/linux/install.sh`, `packaging/linux/uninstall.sh` — per-user installation under `$XDG_DATA_HOME` and `xdg-mime default` registration.

`validate_desktop_entry(text)` checks the generated entries against the desktop-entry rules used by the tests: mandatory keys, no spaces next to `=`, one main group, recognised field codes, `%` escaping and a trailing `;` on `MimeType`.

## 10. Single-instance dispatcher

The first Formularly process holds a per-user lock and listens on a named pipe (Windows) or Unix socket (Linux and macOS); later opens connect to it, focus the existing window and reuse the loaded editor instead of starting a second copy.

### 10.1 Endpoint and election

| System | Endpoint | Lock file |
|---|---|---|
| Windows | `\\.\pipe\formularly-open-<id>` | `instance-<id>.lock` |
| Linux | abstract Unix socket `@formularly-open-<id>` | `instance-<id>.lock` |
| macOS/other | `<runtime>/formularly-open-<id>.sock` (short temp fallback if the path exceeds 100 bytes) | `instance-<id>.lock` |

`<id>` is the first 12 hex characters of SHA-256 over OS name, config folder, user name and uid, so two users or two isolated profiles never share an endpoint. The runtime folder is `$XDG_RUNTIME_DIR/formularly-<uid>` on Linux, `%APPDATA%\Formularly\run` on Windows and `~/Library/Application Support/Formularly/run` on macOS; `FORMULARLY_RUNTIME_DIR` overrides it.

The first process acquires the lock without blocking, writes `instance.json` with pid, address, transport and a random 32-byte secret (mode `0600`), and starts the accept loop. A second process fails the lock and connects instead.

### 10.2 Messages

Every connection authenticates with the instance secret through a challenge-response handshake and exchanges one JSON object. Requests:

| Request | Meaning |
|---|---|
| `{"action": "ping"}` | Liveness check; response includes pid and opening mode. |
| `{"action": "state"}` | Current active equation and opening mode. |
| `{"action": "open", "token": "fq1..."}` | Consume the token, load the equation, focus the window. |
| `{"action": "open", "request": {equationId, ...}}` | Mint and consume in one call when the caller already read the payload. |
| `{"action": "focus"}` | Bring the window to the front without changing the equation. |
| `{"action": "open_file", "path": "..."}` | Open an `.eqe`/`.fqeq` file. |
| `{"action": "set_mode", "mode": "panel"\|"window"}` | Change the persisted opening mode. |

Responses always include `ok`, `pid`, and either the result fields (`equationId`, `document`, `rev`, `mode`, `payload`, `focused`) or `code` and `error`. Handler exceptions are caught and returned as `{"ok": false, "code": ..., "error": ...}`; they never crash the listener. A timeout is reported when a connection is established but no response arrives within 3 seconds.

### 10.3 Stale state and pending queue

Socket files on macOS and the instance record can be left by a crash. On a failed connection, stale cleanup takes the lock without blocking: if it acquires the lock, the previous process is gone and the record and socket are removed; if the lock is held, the live instance is left alone.

When no instance is running, `formularly open` and `/api/open/launch` append the request (token, equation metadata, payload, expiry) to `pending-<id>.json` (mode `0600`, atomic replace, file lock). `GET /api/open/pending`, `POST /api/open/pending/take` and `POST /api/open/pending/clear` expose it, and `formularly open --print-url` reports the pending or web address on the command line. Pending entries expire with their token; a successful consume removes the entry.

## 11. Local HTTP API

All routes live under `/api/open/` on the existing local Formularly server (loopback only, `native/crates/formularly-server`). The same logic runs in a standalone server started with `formularly serve` and in the single-instance listener, which answers `instance stop` with a clean shutdown.

| Method and path | Body / query | Result |
|---|---|---|
| `POST /api/open/request` | `{equationId, document?, rev?, mode?, host?, action?, source?, payload?, ttl?, webBase?}` | `{ok, requestId, token, url, webUrl, equationId, document, rev, mode, host, action, source, createdAt, expiresAt, expiresIn, hasPayload}` |
| `POST /api/open/launch` | same as `request` plus `excludeWindow?` | Tries the running instance first; otherwise persists the request and reports `{via: "instance"\|"launcher"\|"pending", launched, focused, webUrl, url, token, ...}` |
| `POST /api/open/consume` | `{token, equationId?}` | `{ok, equationId, document, rev, mode, host, action, source, requestId, openedAt, payload, wasPending}`; sets active equation |
| `GET /api/open/resolve?token=...` or `POST /api/open/resolve` | token | `{ok, valid, consumed, pending, equationId, document, rev, mode, host, action, issuedAt, expiresAt, expiresIn}` without consuming |
| `GET /api/open/active` | — | `{ok, active, openMode}` |
| `POST /api/open/active` | `{equationId, document?, rev?, mode?, windowId?}` or `{clear: true}` | `{ok, active}` |
| `GET /api/open/mode` | — | `{ok, openMode}` |
| `POST /api/open/mode` | `{mode: "panel"\|"window"}` | `{ok, openMode}` |
| `GET /api/open/pending` | — | `{ok, pending: [...]}` |
| `POST /api/open/pending/take` / `clear` | — | `{ok, taken\|cleared}` |
| `POST /api/open/cancel` | `{token}` | `{ok, cancelled, alreadyConsumed, requestId}` |
| `GET /api/open/health` | — | `{ok, service: "eqopen", version, openMode, active, pending}` |

Status codes: `200` success, `204` preflight, `400` malformed request or token, `403` bad signature or refused origin/host, `404` unknown route, `409` token belongs to another equation, `410` expired, already consumed or cancelled, `413` payload above 1 MiB, `502` launcher failed, `503` replay guard or IPC unavailable, `504` running instance timed out.

Request checks:

* Client address must be loopback.
* The `Host` header must be `localhost`, `127.0.0.1`, `::1`, `*.localhost` or the configured bind host (DNS-rebinding protection).
* If an `Origin` header is present it must match `allowedOrigins` in settings (defaults: `http://localhost:*`, `https://localhost:*`, `http://127.0.0.1:*`, `https://127.0.0.1:*`, `http://[::1]:*`, `https://[::1]:*`, `null`). Allowed origins are echoed in `Access-Control-Allow-Origin` with `Vary: Origin`; `OPTIONS` returns `204` with the allowed methods and headers. Requests without `Origin` (command line, same-process desktop) are allowed.
* Bodies must be JSON objects no larger than 2 MiB. Unknown methods or paths return JSON errors with `ok: false`.

Example:

```http
POST /api/open/request HTTP/1.1
Host: 127.0.0.1:8000
Content-Type: application/json

{"equationId":"eq_ABC123DEF456","document":"paper.docx","rev":4,"mode":"window","host":"word","payload":{"ast":{"version":1,"type":"math","children":[]},"latex":"x^2"}}
```

```json
{"ok":true,"requestId":"Lsqkpzy5m6YMDkoQ","token":"fq1.eyJh...","url":"formularly://open?token=fq1.eyJh...","webUrl":"http://127.0.0.1:8000/#open=fq1.eyJh...","equationId":"eq_ABC123DEF456","document":"paper.docx","rev":4,"mode":"window","host":"word","action":"open","source":"api","createdAt":1797840467.0,"expiresAt":1797841367.0,"expiresIn":900,"hasPayload":true}
```

## 12. Client hooks

### 12.1 Browser and desktop app (`open-incoming.js`)

```js
import { installOpenIncoming, openEquation, requestOpenToken } from './ui/open-incoming.js';

installOpenIncoming({
  load: (result) => {
    // result: { equationId, document, rev, mode, payload: { ast, latex, meta } }
    if (result.payload?.ast) editor.setDoc(result.payload.ast);
  },
  onError: (error) => toast(`Could not open equation: ${error.message}`, 'error'),
});

// From a button or menu: focus the desktop app, or open the web URL.
await openEquation(fetch, { equationId, document, rev, mode: 'panel', host: 'web' });
```

`installOpenIncoming` reads `#open=<token>` (or `?open=<token>`), validates the token shape, posts to `/api/open/consume`, awaits `load`, reports `/api/open/active`, strips the token from the address bar with `history.replaceState`, sets `document.documentElement.dataset.formularlyOpenMode`, and re-checks on `hashchange`. Failures go to `onError` and never become unhandled rejections.

### 12.2 Word and PowerPoint add-in (`open-link.js`)

```js
import {
  buildProtocolUrl, buildWebDeepLink, buildEquationLink, buildAltText,
  parseOpenLink, findOpenTarget, launchOpen, requestOpen, consumeOpen, setActiveEquation,
} from './open-link.js';

const target = findOpenTarget({ hyperlink: selection.hyperlink, altText: shape.altText, tag: shape.tag });
// { kind: 'id'|'protocol'|'web', equationId?, token?, ... }
const result = await launchOpen(fetch, 'https://localhost:8443', {
  equationId: target.equationId, document: docId, rev, mode: 'window', host: 'word', payload,
});
if (result.via === 'pending' && result.webUrl) window.open(result.webUrl, '_blank', 'noopener');
```

The helpers mirror the service parser for protocol, web and marker forms, including the 4096-character limit, scheme check, credential rejection and marker extraction from alt text and tags.

### 12.3 Desktop shell

The desktop shell adds a single-instance lock, forwards second-instance arguments and macOS `open-url` events, parses `--open-url`, `--open-object`, `formularly://` URLs, web deep links and `.eqe`/`.fqeq` files, asks `/api/open/request` for a token when it only has an id or a file, and loads `<backend>/#open=<token>` in the existing window. The Windows OLE server (section 4) runs in the same `formularly` executable when started with `/Embedding`.

## 13. Failure modes

| Situation | Behaviour |
|---|---|
| Token malformed or unknown field | `400`, code `malformed` / `invalid_field`; CLI exits 2. |
| Signature mismatch or wrong key | `403`, code `bad_signature`; CLI exits 2. |
| Expired token | `410`, code `expired`; CLI exits 3. |
| Replayed or cancelled token | `410`, code `already_consumed`; CLI exits 3. |
| Token for another equation | `409`, code `equation_mismatch`. |
| No running instance | Pending record written; browser opened at `webUrl` unless `--no-browser`; CLI reports `via: "web"` or `"pending"`. |
| Running instance does not answer | `504`; CLI exit 4. |
| Launcher fails | HTTP `502` with the exception message. |
| Non-local `Host` or `Origin` | `403`, code `forbidden`. |
| Pending file or replay guard unreadable | `503` with the file error; never silently treated as empty. |
| Unsupported file suffix or missing file | CLI exit 2 with `unsupported_file` / `file_not_found`. |
| OLE class not registered (wrong key layout, missing `LocalServer32`) | Word shows "The server application, source file, or item cannot be found"; `scripts\windows\verify.ps1` reports the missing subkey default value. |
| Equation object has no readable payload | The server reports the damaged object instead of opening an empty editor; the picture in the document is left untouched. |

## 14. Limits and verification status

* The OLE server is part of the native application (`native/crates/formularly-ole/src/win`, Windows only). It implements the class factory registration on `/Embedding`, `IOleObject`, `IDataObject` and `IPersistStorage`, and reads and writes the `Formularly Equation` and `Formularly Preview` streams. On other systems the crate builds a stub and the add-in/URL paths are used. The COM layer is checked with `cargo check --target x86_64-pc-windows-msvc`; starting it from real Word and PowerPoint is covered by [TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md) and was run on Windows 11 with Microsoft 365 Word and PowerPoint for 0.3.0.5 and 0.3.0.6; macOS remains **not verified**.
* Word for Mac and PowerPoint for Mac have no third-party OLE server support; they use the generated VBA template/add-in with `AppleScriptTask` hooks (double-click edit session, update in place, paste command), the add-in pane, the `formularly://equation/<id>` link and the document open path. The scripts, VBA projects, plist declarations and endpoint behaviour are covered by structural/generator, mock-host/HTTP and dry-run tests; the hooks have not been executed in Word or PowerPoint for Mac, and the macOS pasteboard writer uses the Objective-C runtime directly and was not run on a Mac.
* The Swift file is source for the app target; it is compiled when the macOS bundle is built with Xcode. The macOS and Windows paths are exercised by structural, dry-run and package tests; real Word/PowerPoint runs on those systems are recorded with the test plan.
* The Office add-in JavaScript is delivered as ES modules next to the existing add-in files; it is checked by mock-host tests, the Chromium focus-preview check and the Chromium mock-host check (`tests/e2e/test_office_taskpane_mockhost.py`). Word and PowerPoint for the web are **not verified in a real web Office session**; the pane reports the host limits above and does not claim to have stored metadata where PowerPointApi 1.7 is unavailable. The unused `office/shared/edit-bridge.js` helper was removed; the task panes use `office/shared/own-equation.js`, `word-addin.js` and `pptx-addin.js`.
