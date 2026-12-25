# formularly-ole

Formularly equation objects and the out-of-process OLE server used by Word and
PowerPoint on Windows.

| Module | Contents |
| --- | --- |
| `cfb` | Compound File Binary reader and writer (versions 3 and 4) |
| `oleobject` | `\x01CompObj`, `\x01Ole`, `\x03ObjInfo`, `Formularly Equation`, `Formularly Preview`; build, parse and probe a `.bin` object |
| `embed` | Word and PowerPoint anchor markup and package helpers |
| `protocol` | Class identity, verbs, clipboard formats, geometry units, command-line classification, open mode |
| `document` | The equation document: canonical JSON payload, preview picture, render geometry, updates |
| `streams` | Stream codecs and the mapping between a stream snapshot and an equation object |
| `session` | The editor hand-off contract (`request.json`, `equation.eqe`, `result.json`) |
| `registry` | The per-user class registration layout |
| `win` | The COM local server (`IClassFactory`, `IOleObject`, `IDataObject`, `IPersistStorage`), class registration and the launcher |

## Starting the server

The native application binary forwards its command line to
`formularly_ole::win::try_run_from_command_line()` before its normal work:

```rust
fn main() {
    if let Some(code) = formularly_ole::win::try_run_from_command_line() {
        std::process::exit(code);
    }
    // normal application start
}
```

Recognised switches (case-insensitive, `/` or `-` prefix):

| Switch | Action |
| --- | --- |
| `/Embedding`, `-Embedding`, `--ole-server` | Start the COM local server; an optional CLSID argument must name `Formularly.Equation` |
| `/Automation`, `-Automation` | Same activation path |
| `/RegServer` | Write the per-user class registration and exit |
| `/UnregServer` | Remove the per-user class registration and exit |
| `--version` | Print the product version and exit |

COM appends `-Embedding` to `LocalServer32`, so the registry value is the
executable path alone.

## COM behaviour

* **Registration** — `CoInitializeEx(COINIT_APARTMENTTHREADED |
  COINIT_DISABLE_OLE1DDE)`, then `CoRegisterClassObject` for
  `{14209B92-0A1B-571E-AF61-84383679BB38}` with
  `CLSCTX_LOCAL_SERVER | REGCLS_MULTIPLEUSE | REGCLS_SUSPENDED`, followed by
  `CoResumeClassObjects`. The message loop pumps until all objects are
  released (or until two minutes pass without an object being created).
* **`IClassFactory`** — `CreateInstance` creates the object and queries the
  requested interface; aggregation is refused with `CLASS_E_NOAGGREGATION`.
  `LockServer` keeps the server alive while a lock is held.
* **`IOleObject`** — verbs `0` (`&Open`) and `1` (`&Edit`); `DoVerb` opens the
  editor for the primary, show, open and edit verbs and hides for
  `OLEIVERB_HIDE`; `GetExtent`/`SetExtent` use HIMETRIC units (2540 per
  inch), derived from `render.width_pt`/`height_pt` or the preview picture's
  own header; `GetUserClassID` returns the class identifier; `GetUserType`
  returns `Formularly Equation` (or `Formularly` for the application name);
  `Advise`/`Unadvise` keep advise sinks and `Update` sends `OnDataChange`;
  `GetMiscStatus` reports a device-independent, non-linkable object.
* **`IDataObject`** — `Formularly Equation Data` and `Formularly Equation`
  (canonical JSON payload, `TYMED_HGLOBAL`), `LaTeX` (UTF-8), `CF_UNICODETEXT`
  (UTF-16LE), `CF_TEXT` (Windows-1252), `Formularly Equation Preview` (raw
  picture bytes), and depending on the preview kind `CF_METAFILEPICT` (WMF,
  `TYMED_MFPICT`), `CF_ENHMETAFILE` (EMF, `TYMED_ENHMF`), `PNG` or
  `image/svg+xml`. `SetData` accepts the JSON payload (full payload, `.eqe`
  document, bare AST or record), replaces the preview from a picture medium,
  or stores pushed text as `extra.pendingLatex` for the editor to parse.
  `GetClipboardData` returns a read-only snapshot data object.
* **`IPersistStorage`** — `InitNew` writes a blank equation; `Load` reads the
  five streams (an empty storage starts a blank equation, a mismatched
  preview digest is re-recorded on the next save); `Save` writes
  `\x01CompObj`, `\x01Ole`, `\x03ObjInfo`, `Formularly Equation` and
  `Formularly Preview` and commits the storage; `SaveCompleted` and
  `HandsOffStorage` follow the usual embedded-object protocol.

## Editing hand-off

When a verb opens the editor, the server creates a private session directory
(`%LOCALAPPDATA%\Formularly\ole\session-<pid>-<nanos>-<n>`, override with
`FORMULARLY_OLE_SESSION_DIR`) and writes:

* `request.json` — `format: "formularly-ole-session"`, `version: 1`,
  `equationId`, `rev`, `kind`, `mode` (`panel` or `window`), `payload`,
  `previewFile`, `previewKind`, `previewSha256`, `widthPt`, `heightPt`,
  `baselinePt`, `equationFile` and optional `container` names;
* `preview.bin` — the current preview picture;
* `equation.eqe` — the equation as an editor document
  (`format: "equation-editor"`, `version: 1`, `ast`, `latex`, `preferences`,
  `savedAt`, `pendingLatex`, plus the full `object` payload).

The application is started as

```
Formularly.exe --open-object <session>/equation.eqe --ole-session <session> [--window]
```

and writes `result.json` into the session directory:

```json
{"status": "saved", "equation": { … }, "previewFile": "result-preview.bin"}
```

or `{"status": "cancelled"}`, `{"status": "unchanged"}`,
`{"status": "failed", "error": "…"}`. The updated preview picture is written to
`result-preview.bin` (or the file named by `previewFile`). On `saved` the
server validates the payload, keeps the object's `id`, advances `rev`, records
the new picture and its SHA-256 digest, marks the object dirty and notifies
advise sinks. Closing the editor process without a result document is treated
as `cancelled` after a short grace period.

The open mode is read from the user's settings file
(`%APPDATA%\Formularly\settings.json`, key `openMode`: `panel` or `window`),
unless the server configuration pins it.

## Class registration (`/RegServer`)

All values live under `HKEY_CURRENT_USER\Software\Classes`; every COM value is
a subkey whose default value holds the data:

```
Formularly.Equation                       (default) Formularly Equation
    CLSID                                 (default) {14209B92-…}
    Insertable                            (default) ""
    DefaultIcon                           (default) "<exe>",0
    Protocol\StdFileEditing\Server        (default) "<exe>"
    Protocol\StdFileEditing\Verb\0        (default) &Open
    shell\open\command                    (default) "<exe>" --open-object "%1"
Formularly.Equation.1                     (default) Formularly Equation
    CLSID                                 (default) {14209B92-…}
CLSID\{14209B92-…}                        (default) Formularly Equation
    ProgID                                (default) Formularly.Equation
    VersionIndependentProgID              (default) Formularly.Equation
    LocalServer32                         (default) "<exe>"
    InProcHandler32                       (default) ole32.dll
    Verb\0                                (default) &Open,0,2
    Verb\1                                (default) &Edit,0,2
    AuxUserType\2                         (default) Equation
    AuxUserType\3                         (default) Formularly Equation
    MiscStatus                            (default) 0
    DataFormats\GetSet\0..5               (default) Formularly Equation Data, Formularly Equation,
                                                    CF_METAFILEPICT, CF_ENHMETAFILE, CF_UNICODETEXT, LaTeX
formularly                                URL protocol handler and DefaultIcon
.eqe                                      Formularly.EquationFile association
```

`/UnregServer` removes those keys and the `Formularly` value under
`HKEY_CURRENT_USER\Software\RegisteredApplications`.

## Tests

The portable modules (`protocol`, `document`, `streams`, `session`, `registry`,
`win` configuration) and the full editing hand-off have unit and integration
tests that run on any system with `cargo test -p formularly-ole`. The Windows
COM layer is checked with
`cargo check --target x86_64-pc-windows-msvc -p formularly-ole --all-targets`;
its unit tests run on Windows (`cargo test -p formularly-ole --target
x86_64-pc-windows-msvc`). The real double-click exchange through Word and
PowerPoint requires a Windows system with Office and the class registered.
