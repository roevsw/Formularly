# Word and PowerPoint test plan

This plan checks Formularly 0.4.1.0's own equations in the programs themselves: Microsoft 365 Word and PowerPoint on Windows 11, Word and PowerPoint on macOS (Apple Silicon and Intel), and Word and PowerPoint for the web on any operating system, including Linux.

Every case checks **Formularly's own equation**: a vector picture drawn by Formularly that stays sharp at every zoom and in print, carrying the lossless Formularly payload (AST, revision, hashes, measurements), embedded as an OLE object of class `Formularly.Equation` on Windows and carried by the picture on the other systems. A case passes only when the equation is Formularly's own object and opens in Formularly. Word or PowerPoint native maths (OMML, `a14:m`) and content controls are failures, except in the two cases that exercise the explicit **Convert to Word equation** command and the conversion of legacy documents.

The plan has two parts. The **local pre-flight** runs on any computer without Office and checks what can be checked from the command line: the application version, the local HTTPS service, the manifests and the registration. The **host cases** need real Word and PowerPoint; each has an id so results can be recorded in the table at the end.

**Normal-start rule.** Start Word and PowerPoint the way a user starts them — from the Start menu, or by opening a document in File Explorer — for every Windows result. Do not start them from a script, a test harness, a shell, `New-Object -ComObject` or a process inside a job object: such a Word starts the object server itself, so double-click can appear to work there while it fails for a real user. Word for Mac and PowerPoint for Mac are started from Finder or Launchpad. Record how each host was started with the result.

---

## 1. What runs where

| System | Word | PowerPoint | How the add-in is loaded | How a double-click opens Formularly | What the document stores |
|---|---|---|---|---|---|
| Windows 11 + Microsoft 365 | Desktop Word | Desktop PowerPoint | `scripts\office\sideload.ps1 install` (per-user registry), Upload My Add-in, or a shared folder catalog | The OLE verb `&Open,0,2` starts `formularly.exe /Embedding` (`LocalServer32`); the server loads the equation and opens the panel or a separate window | `w:object` + VML `v:shape`/`v:imagedata` + `o:OLEObject ProgID="Formularly.Equation"` and `word/embeddings/eqe_<id>.bin`; vector picture `word/media/eqe_<id>.emf` or `.wmf` (Word). `p:graphicFrame` + `p:oleObj progId="Formularly.Equation"` + `p:embed` and `ppt/embeddings/eqe_<id>.bin`; picture `ppt/media/eqe_<id>.emf` or `.wmf` (PowerPoint) |
| macOS (Apple Silicon, Intel) | Word for Mac | PowerPoint for Mac | `scripts/office/sideload.sh install` (copies manifests into the app `wef` folder) or Upload My Add-in | The add-in pane or a `formularly://` link (or the generated VBA/AppleScript helper) sends the equation payload to the local service and opens the panel or a separate window; Word for Mac does not host third-party OLE servers | The same own-object package written by the local service; the add-in requests a high-DPI PNG picture carrier that carries the payload in its text chunks (EMF/WMF on Windows desktop) |
| Word/PowerPoint for the web (any system, including Linux) | Browser | Browser | Home > Add-ins > More Settings > Upload My Add-in | The Office.js add-in calls the local `/api/open/request` or `/api/open/launch` endpoint; the single-use token stays in the URL fragment. A browser host cannot launch an external program from a double-click on a picture, so the add-in pane's Load/Update action is the edit route | Word for the web inserts a high-DPI PNG picture carrier with the payload in `iTXt formularly.equation`, alt text `Formularly equation <id> rev <n>` and a document customXmlPart (Word for the web does not embed OLE objects). PowerPoint for the web inserts a one-slide deck with the own `p:graphicFrame`/`p:oleObj`, `FEQ_ID`/`FEQ_REV`/`FEQ_HASH`/`FEQ_KIND` shape tags and, where PowerPointApi 1.7 is available, a presentation customXmlPart with the JSON metadata |

Expected behaviour by system for the central cases:

| Check | Windows 11 desktop | macOS | Web (any system) |
|---|---|---|---|
| Vector picture sharp at 400 % zoom and in print | EMF/WMF vector, no fonts needed | PNG picture carrier at 300 dpi with the payload (requested by the add-in on Mac and the web) | PNG picture carrier at 300 dpi with the payload |
| Double-click opens Formularly with that equation | OLE server `formularly /Embedding` | Add-in pane or `formularly://` handler | Add-in pane Load/Update action (a browser host cannot launch an external app from a picture double-click); Word web updates the PNG picture in place, PowerPoint web inserts an edited equation as a new slide |
| Word/PowerPoint equation editor opens | Never | Never | Never |
| Display equation centred, inline equation on the text baseline | Yes | Yes | Yes |
| Numbered equation shows `(1)`, `(2)`, … | Yes, Word `SEQ`/`REF` fields | Yes | Yes, literal `(n)` text |
| Without Formularly: display and print | Picture shows and prints as drawn | Picture shows and prints as drawn | Picture shows and prints as drawn |

The Word/PowerPoint for the web section also applies to Linux, where no desktop Office exists.

---

## 2. Local pre-flight (no Office needed)

What you need: the built `formularly` application (from `native/` – `cargo build --release -p formularly-cli`, or the installed binary) and this checkout. The Office setup helpers are built into the native `formularly office` command; no Python is needed.

From the checkout root:

```bash
formularly --version
formularly selftest
formularly validate examples/quadratic-formula.docx
formularly validate examples/equation-samples.docx
formularly validate examples/equation-samples.pptx
```

* `--version` prints `0.4.1.0` and exits 0.
* `selftest` runs the built-in checks (tool registry, solve, differentiate, integrate, balance, units, check, matrix determinant, document build, MCP initialise) and prints `10/10 checks passed`.
* `validate` prints JSON with `"ok": true` and an empty `errors` list for each example. The examples contain Formularly own equations, not OMML: in the `.docx` the equation run has `w:object`, VML `v:shape`/`v:imagedata`, `o:OLEObject ProgID="Formularly.Equation"`, `word/embeddings/eqe_<id>.bin` and a vector `word/media/eqe_<id>.emf` or `.wmf`; in the `.pptx` the slide has `p:graphicFrame` → `a:graphicData` URI `…/presentationml/2006/ole` → `mc:AlternateContent` → `p:oleObj progId="Formularly.Equation"` with `<p:embed/>`, a `p:pic` fallback, `ppt/embeddings/eqe_<id>.bin` and a vector picture; there is no `m:oMath`/`a14:m` and no `w:sdt` next to the equation. `formularly inspect examples/equation-samples.docx` lists each equation with its id, kind, anchor, picture format and LaTeX.

The readiness helper checks both manifests (GUID, version, host, permissions, URL origins, every `resid` resolving to a resource, icon PNG sizes matching their names), checks that both add-in panes load `office.js` and that every relative script and style exists, starts the local server on a free port and fetches the health endpoint, every manifest URL, the tool list and both document export endpoints, then reports the certificate and the `formularly://` / `.eqe` registration state:

```bash
formularly office doctor
formularly office doctor --https
formularly office doctor --live https://localhost:8443
formularly office doctor --json > readiness.json
formularly office doctor --skip-protocol
```

Exit code 0 means no failures. Warnings are informational (for example the certificate is not trusted yet); `--strict` turns warnings into a failure. On Windows, `scripts\office\office_check.ps1` finds Python 3.10+ and forwards every option:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\office\office_check.ps1
powershell -ExecutionPolicy Bypass -File scripts\office\office_check.ps1 -Https -Strict
```

The certificate helper creates the local development certificate (`localhost-cert.pem`, `localhost-key.pem`, `localhost-cert.cer`) in the per-user certificate folder (`FORMULARLY_TLS_DIR`, then `FORMULARLY_HOME/data/certificates`, then the platform data folder: `%LOCALAPPDATA%\Formularly\certificates` on Windows, `~/Library/Application Support/Formularly/certificates` on macOS, `~/.local/share/formularly/certificates` on Linux). It is a self-signed CA:FALSE leaf (`basicConstraints` critical CA:FALSE, `keyUsage` critical `digitalSignature,keyEncipherment`, `extendedKeyUsage` `serverAuth`) with subject alternative names `localhost`, `127.0.0.1` and `::1`:

```bash
formularly office cert ensure      # create or reuse
formularly office cert status      # details and trust state
formularly office cert verify      # key pair, names and a real TLS handshake
formularly office cert trust       # add to the current user's trust store
formularly office cert untrust     # remove it again
```

Start the service the way the add-ins expect it (HTTPS on port 8443):

```bash
formularly serve --https --port 8443 --mcp-port 8765
```

The desktop app and the launcher start the same service. Keep it running while Word or PowerPoint is open. Any computer that opens the add-in must be able to reach `https://localhost:8443` and trust the certificate.

Browser sanity check: visit `https://localhost:8443/api/health` (a JSON reply with `"ok": true`) and the Word add-in pane page URL from the manifest (the pane shows "preview mode" outside Word). A certificate warning in the browser means the certificate is not trusted yet — fix that first; Office uses the same trust store as the browser or WebView.

Local mock-host evidence: `python tests/e2e/test_office_taskpane_mockhost.py` drives the real Word and PowerPoint task pane pages in Chromium against a mock Office.js host and the local service, covering Word-web PNG insert/load/update, Word desktop document insertion without a heading paragraph, PowerPoint-web slide insertion after the selected slide, shape tags, presentation metadata and the PowerPointApi 1.7 limit. It is not a substitute for a real Microsoft 365 web session.

Manifest files:

- Word: `office/word-addin/manifest.xml`
- PowerPoint: `office/powerpoint-addin/manifest.xml`

Sample documents already in the checkout: `examples/quadratic-formula.docx`, `examples/equation-samples.docx`, `examples/equation-samples.pptx`, `examples/quadratic-formula.eqe`. All documents in `examples/` contain Formularly own equations (the picture and OLE object described above).

### 2.1 Limit and script sheet

`docs/screenshots/limits-and-scripts.png` renders every limit and script position from the layout engine. Open the same rows in the editor and insert them into a Word document and a PowerPoint slide (`formularly export --format docx|pptx --latex ...`), then check them at 100 % and at 200 % zoom:

| Row | LaTeX | What must be true |
| --- | --- | --- |
| Display integral | `\int_{-\infty}^{\infty} e^{-x^2}\,dx` | Display-size sign (1.7 em); by default the limits sit **beside** the sign — upper `∞` at the top right and `−∞` at the bottom right — following the sign's italic correction/slant and clearing its ink; the integrand follows the limits column with the exponent tight on `e` and a thin space before `dx`. |
| Inline integral | same source in inline style | Smaller sign (1.25 em) with script-size limits beside the sign (top right and bottom right, following the slant); the body stays on the text line and no ink collides. |
| Display sum | `\sum_{i=1}^{n} \frac{1}{i^2}` | `n` above and `i=1` below the sign, centred on the sign column; relation spacing in `i=1` is tight; the fraction follows the column at full display size. |
| Inline sum | same source in inline style | Script-size limits beside the sign (to the right); nothing overlaps the fraction. |
| Display product | `\prod_{k=1}^{n} k = n!` | Limits above and below the sign, centred, clearing the sign ink. |
| Inline product | same source in inline style | Script-size limits beside the sign to the right. |
| Display union | `\bigcup_{i=1}^{n} A_i = A` | Limits above and below the cup, centred, clearing the cup ink. |
| Inline union | same source in inline style | Script-size limits beside the sign to the right. |
| Display lim | `\lim_{x \to 0} \frac{\sin x}{x} = 1` | `x → 0` centred directly below `lim`; `\to` is a normal short arrow, not a long one, with tight spacing; the fraction follows the operator column. |
| Inline lim | same source in inline style | `x → 0` below `lim` in script size, same alignment. |
| Script positions | `X^{a}_{b} \quad {}^{a}_{b}X \quad \tensor{X}{a}{b}{c}{d}` (display and inline) | Top-right and bottom-right scripts on `X`; pre-scripts at the front top and bottom; tensor pre- and post-scripts share the baseline and clear the base ink. |
| Middle scripts | `\overset{a}{X} \quad \underset{b}{X} \quad \overset{a}{\underset{b}{X}}` (display and inline) | `a` centred over `X`, `b` centred under `X`, and both together centred on the same vertical axis. |
| Explicit limits | `\sum\limits_{i=1}^{n} i \quad \sum\nolimits_{i=1}^{n} i \quad \int\limits_{0}^{1} x\,dx \quad \int\nolimits_{0}^{1} x\,dx` (display) and `\int\limits_{0}^{1} x\,dx \quad \int\nolimits_{0}^{1} x\,dx` (inline) | `\limits` forces limits above/below (an integral's follow the same slant) and `\nolimits` forces right-hand scripts regardless of style. |
| Style switches | `\textstyle\sum_{i=1}^{n} i` and `{\displaystyle\sum_{i=1}^{n} i}` inside inline text | The declaration selects text or display level for the rest of the group: the text-style sum has limits beside the sign, the display-style sum has them above/below. |


In Word and PowerPoint also check a numbered display equation: the number `(1)` must sit level with the equation (its baseline on the maths baseline), not half a line lower; the equation run carries `w:position w:val="-<depth in half-points>"` next to the tab stops and the `SEQ` field. Every EMF in the exported documents must declare `nHandles = objects + 1` (index 0 is reserved) and select only objects it created; a picture with one pen and one brush (sum, determinant, labelled arrow, integral) is fully visible in Word and PowerPoint, and `formularly validate` reports no error.

---

## 3. Windows 11 with Microsoft 365

### 3.1 One-time setup

1. Open PowerShell in the checkout root (Shift+right-click the folder > "Open PowerShell window here").
2. Create the certificate and trust it for the current user. Windows shows a security warning dialog; choose **Yes**. No administrator rights are needed.

   ```powershell
   formularly office cert ensure
   formularly office cert trust
   ```

   Alternatively let the sideload script do both in one command:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install -TrustCert
   ```

3. Register the add-in manifests for the current user:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install
   ```

   This writes one string value per manifest under `HKEY_CURRENT_USER\Software\Microsoft\Office\16.0\Wef\Developer`, named by the manifest Id and pointing at the manifest file. `status` lists what is registered; `uninstall` removes it. The same page can be sideloaded by hand: in Word or PowerPoint choose **Home > Add-ins > More Add-ins** (in some builds **Insert > Get Add-ins > My Add-ins**) **> Upload My Add-in** and pick the manifest XML file. For a shared folder catalog instead, share a folder, copy both manifests into it and register the share:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\office\catalog.ps1 add -Url \\server\share\FormularlyAddins -CopyManifests
   ```

   Office then lists the add-ins under **Home > Add-ins > Shared Folder**; `catalog.ps1 status` and `catalog.ps1 remove` manage the entry.
4. Install Formularly and check the registration. The default per-user install needs no administrator rights; for Word and PowerPoint started from the Start menu, install machine-wide from an elevated PowerShell window:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
   powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1
   ```

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -MachineWide
   powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1 -MachineWide
   ```

   The per-user install writes the OLE class layout under `HKCU\Software\Classes` described in section 3.6; the machine-wide install writes it under `HKLM\Software\Classes` and removes a legacy per-user registration. `-DryRun` prints what it would do and changes nothing: no registry key, no folder, no download, no process.
5. Start the local service (see Local pre-flight) and leave the window open.
6. Quit Word and PowerPoint completely, then start them again. A newly registered manifest is only read at start-up.

If the ribbon still shows an older version of the add-in, clear the Office cache and restart Office: delete the contents of `%LOCALAPPDATA%\Microsoft\Office\16.0\Wef\` (close all Office windows first).

### 3.2 Word walkthrough

Do these in order in a new blank document: install, open, insert, double-click, edit, save, reopen.

1. **Open Word** and create a blank document. The ribbon shows an **Equations** tab with a **Formularly** group: **Insert Equation**, **Edit Equation** and **Calculate Selected Equation** (case W1). If the tab is missing, see Troubleshooting.
2. **Insert an equation:** click **Insert Equation**, type `\frac{-b \pm \sqrt{b^2-4ac}}{2a}` in the LaTeX box, keep **Display equation** ticked, click **Insert equation**. Formularly's own equation appears at the cursor: a sharp vector picture inside an embedded `Formularly.Equation` object (not a Word equation, no content control). The pane reports the equation id, revision, picture and embedded-object parts (W2).
3. **Save** the document as `formularly-check.docx` (W3 checks the package contents).
4. **Double-click the equation** in the document (W4). Formularly opens with the equation loaded — in a panel beside the document or in a separate window, depending on the opening behaviour setting. Word's own equation editor must not open, and Word must not show "The server application, source file, or item cannot be found" or wait before Formularly appears.
5. **Edit:** change the LaTeX (for example replace `-4ac` with `-4ac+0`), apply the update, and confirm the equation in the document changes to the new vector picture (W5).
6. **Save the document**, close Word, and open `formularly-check.docx` again (W6). Double-click the equation: the edited equation loads with the same content; nothing was lost or rewritten.
7. **Reopen on another computer:** copy the `.docx` to a computer without Formularly (or open it in Word for the web without the add-in) and confirm the equation still displays and prints exactly as drawn (W7).
8. Run the package checks on the saved file:

   ```powershell
   formularly validate formularly-check.docx
   formularly inspect formularly-check.docx
   ```

   `validate` must report `"ok": true` with an empty `errors` list; `inspect` lists each equation with its id, kind, anchor, picture format and LaTeX (W8).

### 3.3 Word cases

| Id | Action | Expected result |
|---|---|---|
| W1 | Open Word, start a blank document | **Equations** tab with **Insert Equation**, **Edit Equation**, **Calculate Selected Equation**; the pane reports the Word host |
| W2 | Insert Equation, enter `\frac{-b \pm \sqrt{b^2-4ac}}{2a}`, Insert equation | Formularly's own equation drawn as a vector picture at the cursor inside an embedded `Formularly.Equation` OLE object; pane confirms id, revision, picture and embedded-object parts; not OMML and no content control |
| W3 | Save as `.docx`; inspect `word/document.xml`, `word/media/`, `word/embeddings/`, `customXml/` and `word/settings.xml` with `formularly validate`/`inspect` | `w:object` + VML `v:shape`/`v:imagedata` + `o:OLEObject Type="Embed" ProgID="Formularly.Equation"` → `word/embeddings/eqe_<id>.bin`; vector `word/media/eqe_<id>.emf` or `.wmf`; `Formularly Equation` stream with the canonical payload; `customXml/item1.xml` record; `compatibilityMode` 15; no `m:oMath`, no `w:sdt` wrapping the equation, no locked control |
| W4 | Double-click the equation | Formularly opens with the equation loaded (panel or separate window per the opening behaviour setting); Word's equation editor does not open; no "server application, source file, or item cannot be found" dialog and no long wait |
| W5 | Edit the LaTeX in Formularly and update | The picture in the document changes; the revision increases; the `Formularly Equation` stream and `Formularly Preview` are rewritten; the picture stays vector |
| W6 | Save, close Word, reopen the document, double-click the equation | Same equation content loads; no loss, no "changed" warning, revision preserved; Word's equation editor does not open |
| W7 | Open the saved document without Formularly (another PC or Word for the web without the add-in) and print to PDF | The equation shows and prints exactly as Formularly drew it; sharp at 400% zoom and in the PDF |
| W8 | `formularly validate` and `inspect` on the saved file | `"ok": true`, no errors; equations listed with ids, kinds, anchors, picture formats and LaTeX |
| W9 | Place an inline equation in a sentence and change the text size; zoom to 400% | Inline equation sits on the text baseline (`w:position` lowering matches the stored baseline), scales with the text and stays sharp at every zoom |
| W10 | Insert a display equation alone on its line (unnumbered and numbered) | Centred on its own line, not left-aligned; numbered layout keeps the number on the right tab stop |
| W11 | Insert a numbered display equation and a cross-reference to it; renumber | Number is right-aligned on the centre/right tab stops and displays `(1)`; the reference shows the number and follows a renumber |
| W12 | Copy an equation, paste it in the same document and in a second document | Both stay Formularly own equations; the copy has its own id and revision 1; double-click opens both in Formularly |
| W13 | Resize and move the equation, restyle the paragraph in Word, save, reopen, double-click | Stored payload, revision and picture are unchanged; the aspect ratio is locked; `formularly reconcile` reports no content change |
| W14 | Insert a plain Word equation (Insert > Equation), put the cursor in it, click **Load equation at cursor**, then **Update in place** | The native equation loads; updating replaces the OMML with a Formularly own equation (OLE object + vector picture, no content control, no OMML remains) |
| W15 | Open a 0.1/0.2 document made with Formularly (for example an older `equation-samples.docx` with OMML) in Formularly | Each Word equation becomes a Formularly own equation; structure is kept: `\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}` (relation outside the operator body), `\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}`, `\mathrm{det}(A)`, chemistry `\ce{2H2 + O2 ->[ignition] 2H2O}`; double-click opens Formularly |
| W16 | Use the optional **Convert to Word equation** command on one equation (`formularly to-word-equations formularly-check.docx --id eq_… --out word.docx`) | Only that equation becomes a plain Word equation (OMML); the others stay Formularly own equations; the command is explicit and never applied by default |
| W17 | Switch the opening behaviour setting between panel (A) and separate window (B), restart Formularly, double-click an equation | Each double-click uses the selected mode and the choice persists |
| W18 | Click **Calculate Selected Equation** with the cursor in an equation, or type `x^2 - 5x + 6 = 0` and click **Calculate input** | The pane shows the result; **Insert result after selection** / **Replace selection with result** insert a Formularly own equation (not OMML) |
| W19 | `formularly format formularly-check.docx --size 24 --out formatted.docx` then open `formatted.docx` | Every equation is restyled, still a Formularly own object with a vector picture, and still opens by double-click; hashes and revision are consistent |
| W20 | Insert `\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}`, `\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}` and `\ce{2H2 + O2 ->[ignition] 2H2O}` | The display integral's limits sit beside the sign at the top right (∞) and bottom right (−∞), following the slant, with the integrand close after them (no ∞ below, no stray minus above, no wide gap); `\limits` puts them above and below; the sum's ∞ clears the sign; the reaction arrow stretches under the label; matrix partition lines and chemistry are preserved; all sharp |
| W21 | Open a document containing an `Equation.DSMT4` equation of another editor and run `formularly convert legacy.docx --out own.docx` | The foreign object becomes a Formularly own equation (OLE `Formularly.Equation` + vector picture + payload) with the same content; double-click opens Formularly; no `Equation.DSMT4` object remains |
| W22 | On 64-bit Windows 11 with **32-bit** Microsoft 365 Word and PowerPoint installed (start them normally, as in the normal-start rule), repeat W2, W4, W5, W6 and P2–P4; run `scripts\windows\check-ole.ps1 -Json` and `scripts\windows\check-word.ps1 -Document formularly-check.docx` from both a 64-bit and a 32-bit PowerShell window; also run `scripts\windows\verify.ps1` (or `-MachineWide` for the machine-wide install) | The out-of-process EXE server is independent of Office bitness: the `Formularly.Equation` object inserts, double-click opens Formularly, Update rewrites the picture and data, save/reopen keeps the edit, and paste inserts an own equation exactly as in 64-bit Office. `check-ole.ps1` reports the class present in the native view and the `WOW6432Node` view (both `HKLM` for machine-wide and `HKCU` for per-user), and `CoGetClassObject`/`CoCreateInstance` succeed from both 64-bit and 32-bit processes; `verify.ps1` reports the class and ProgID in both views |
| W23 | Install machine-wide (`install.ps1 -MachineWide` or the MSI), confirm with `verify.ps1 -MachineWide` and `check-ole.ps1 -Json` that `HKLM\Software\Classes` and `HKLM\Software\Classes\WOW6432Node` hold the class, then download `formularly-check.docx` through a browser (Mark of the Web), open it from File Explorer without unblocking it, and run `check-word.ps1 -Document formularly-check.docx`. Try to double-click an equation while Word shows the yellow **Protected View** bar, then click **Enable Editing** and double-click again; repeat with the Word add-in pane open | `check-word.ps1` reports `protected view: yes` and prints the Enable Editing instruction. In Protected View Word blocks the embedded-object verb: no Formularly process starts and no error dialog blames the registration; the add-in pane does not load in Protected View. After **Enable Editing** (yellow bar or File → Info → Enable Editing) double-click opens Formularly with the equation and the pane can load it. The machine-wide class does not change Protected View behaviour: the verb stays blocked in Protected View regardless of where the class is registered |
| W24 | Open an equation in Formularly through the OLE object, then stop the local Formularly service (or remove its session folder) while the editor window is open, then click **Update equation**. Also check the 404/410 session response and a non-connection 500 error | The editor shows the plain **"The document is no longer connected. Your edit was not sent — save or copy the equation to keep it, then close this window."** state; **Save equation** and **Copy equation** still work, **Update equation** is disabled, the address keeps no session token, and no raw "Failed to fetch" message or active Update button is shown. A 404/410 session response shows the same state; an unrelated server error keeps Update enabled and names the failure |

### 3.4 Opening behaviour setting (panel or separate window)

The setting is the user's choice between:

- **A — panel beside the document:** Formularly opens a panel next to the document with the equation loaded, so the document stays visible.
- **B — separate window:** Formularly opens its own window with the equation, the way a stand-alone equation editor does.

Check W17 on Windows, MW6 on macOS and WW6 in the browser. Record which mode was active for W4/W5/W6.

### 3.5 PowerPoint walkthrough and cases

1. Start PowerPoint, open a new blank presentation. The **Equations** tab shows the same three commands (P1).
2. Click **Insert Equation** (or **Edit Equation**), type the LaTeX, click **Insert as new equation slide**. A new slide is inserted after the current slide with Formularly's own equation as a floating OLE frame (`p:oleObj progId="Formularly.Equation"`) and a picture fallback; the pane confirms the slide was inserted (P2).
3. Save, close PowerPoint, reopen the file, and double-click the equation on the slide (P3). Formularly opens with that equation loaded; PowerPoint's equation editor does not open.
4. Edit the equation in Formularly, update, save the presentation, close and reopen (P4). The equation keeps its content and its position and size on the slide.
5. Select the equation shape, click **Attach JSON metadata to selected shape**, then **Load metadata from selected shape** (P5). The pane reports the stored id and loads the LaTeX back.
6. Click **Calculate Selected Equation** on an equation shape, then **Insert result as new slide** (P6).
7. Copy the equation shape and paste it on another slide or another presentation; double-click the copy (P7).
8. Open the saved `.pptx` on a computer without Formularly (or in PowerPoint for the web without the add-in) and print it (P8): the slide shows the same equation.
9. Open `examples/equation-samples.pptx` and inspect its equations (P9); check `formularly validate examples/equation-samples.pptx` (P10).
10. Insert two numbered display equations on slides and renumber (P13): the numbers are `(1)` and `(2)`.

| Id | Action | Expected result |
|---|---|---|
| P1 | Open PowerPoint, **Equations** tab | **Insert Equation**, **Edit Equation**, **Calculate Selected Equation** present; pane reports the PowerPoint host |
| P2 | Type LaTeX, click **Insert as new equation slide** | New slide after the current one with a floating `p:graphicFrame` → `a:graphicData` URI `http://schemas.openxmlformats.org/presentationml/2006/ole` → `mc:AlternateContent` Choice/Fallback `p:oleObj progId="Formularly.Equation"` with `<p:embed/>`; `ppt/embeddings/eqe_<id>.bin`; `ppt/media/eqe_<id>.emf` or `.wmf`; `p:pic` fallback with the same picture; not `a14:m`/OMML and not a plain SVG shape; pane confirms |
| P3 | Save, close, reopen, double-click the equation on the slide | Formularly opens with the equation loaded (panel or separate window per the setting); PowerPoint's own editor does not open |
| P4 | Edit and update, save, close, reopen | Equation content and its position and size on the slide are preserved; the picture is updated and the revision increases |
| P5 | Select shape > **Attach JSON metadata to selected shape** > **Load metadata from selected shape** | Metadata stored on the shape/tags part; loading restores the same LaTeX and revision |
| P6 | Select equation shape > **Calculate Selected Equation** > **Insert result as new slide** | Result slide inserted with the calculated equation as a Formularly own OLE equation |
| P7 | Copy/paste the equation shape within the deck and to another deck; double-click | Copy is still a Formularly own equation and opens in Formularly (own id, revision 1) |
| P8 | Open the saved `.pptx` without Formularly and print/export PDF | Equation displays exactly as drawn and stays sharp |
| P9 | Open `examples/equation-samples.pptx` | Slides open with equations visible; each equation is an OLE equation frame with a vector picture; double-click opens Formularly |
| P10 | `formularly validate examples/equation-samples.pptx` | `"ok": true`, no errors; equations listed with ids and anchors |
| P11 | Resize the slide window / zoom to 400% | Equation stays sharp and keeps its aspect ratio |
| P12 | Save a deck, reopen it, edit an existing equation, save again | The saved equation keeps its data; no duplicate slides are created by editing; frame geometry, z-order and relationship ids are unchanged |
| P13 | Insert two numbered display equations on slides, then renumber | Numbers display `(1)` and `(2)` — never `26` or a raw field code; renumbering updates them |
| P14 | Convert a legacy presentation (`Equation.DSMT4` objects of other editors or picture-only slides) with `formularly convert old.pptx --out own.pptx` | Every equation becomes a Formularly own OLE frame with a vector picture and payload; double-click opens Formularly; no plain SVG picture and no `a14:m` remains |

### 3.6 Windows links, files and installer

The installer writes these keys under `HKEY_CURRENT_USER` (no elevation). Every entry marked `(default)` is the default value of a **subkey**; COM and Explorer read them only that way:

```
HKCU\Software\Classes\Formularly.Equation              (default) "Formularly Equation"
    CLSID                                               (default) {14209B92-0A1B-571E-AF61-84383679BB38}
    Insertable                                          (default) ""
    DefaultIcon                                         (default) "<exe>",0
    Protocol\StdFileEditing\Server                      (default) "<exe>"
    Protocol\StdFileEditing\Verb\0                      (default) Edit
    Protocol\StdFileEditing\RequestDataFormats          (default) Formularly JSON,PNG,SVG,CF_METAFILEPICT
    Protocol\StdFileEditing\SetDataFormats              (default) Formularly JSON,Native
    shell\open\command                                  (default) "<exe>" --open-object "%1"
HKCU\Software\Classes\Formularly.Equation.1            (default) "Formularly Equation"
    CLSID                                               (default) {14209B92-0A1B-571E-AF61-84383679BB38}
HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}
                                                        (default) "Formularly Equation"
    ProgID                                              (default) Formularly.Equation
    VersionIndependentProgID                            (default) Formularly.Equation
    LocalServer32                                       (default) "<exe>"
    InProcHandler32                                     (default) ole32.dll
    Verb\0                                              (default) &Open,0,2
    Verb\1                                              (default) &Edit,0,2
    AuxUserType\2                                       (default) Equation
    AuxUserType\3                                       (default) Formularly 0.4.1.0 Equation
    DataFormats\GetSet\0..5                             (default) Formularly JSON, PNG, SVG, CF_METAFILEPICT, MathML, TeX Input Language
    MiscStatus                                          (value)   0
HKCU\Software\Classes\formularly                        (default) "URL:Formularly Equation Protocol"
    URL Protocol                                        (value)   ""
    DefaultIcon                                         (default) "<exe>",0
    shell\open\command                                  (default) "<exe>" --open-url "%1"
HKCU\Software\Classes\.eqe                              (default) Formularly.EquationFile
HKCU\Software\Classes\Formularly.EquationFile           (default) "Formularly Equation"
    DefaultIcon                                         (default) "<exe>",0
    shell\open\command                                  (default) "<exe>" "%1"
```

| Id | Action | Expected result |
|---|---|---|
| L1 | `powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1` (or `scripts\office\office_check.ps1`) and read the registration section | OLE class, `formularly://` handler and `.eqe` association checks pass: `Formularly.Equation\CLSID`, `LocalServer32`, `ProgID`, `InProcHandler32`, `Verb\0`, `Verb\1` all present as subkeys with default values |
| L2 | In cmd.exe: `start "" "formularly://"` (or click a `formularly://` link) | Formularly opens or focuses its window; a second call reuses the running instance |
| L3 | Double-click `examples\quadratic-formula.eqe` in Explorer | Formularly opens with the equation loaded; edit and save keeps valid JSON |
| L4 | `reg query "HKCU\Software\Classes\Formularly.Equation\CLSID" /ve`, `reg query "HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\LocalServer32" /ve` and the same for `ProgID`, `InProcHandler32`, `Verb\0`, `Verb\1`, `Protocol\StdFileEditing\Server`, `shell\open\command` | Each query returns `(Default)` with the value shown in the key layout above (`{14209B92-…}`, `"<exe>"`, `Formularly.Equation`, `ole32.dll`, `&Open,0,2`, `&Edit,0,2`, …); none is a named value on the parent key |
| L5 | Double-click a `.eqe` file with Formularly closed | Formularly starts and loads the equation |
| L6 | Pass a path that does not exist or a malformed `formularly://` URL | A clear error message; the application does not crash |
| L7 | `formularly.cmd --version` in cmd.exe (and `formularly --version` in PowerShell) | Prints `0.4.1.0`; exit code 0; output is not empty |
| L8 | `powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -DryRun` | Exits 0; prints what it would write; creates no key, no folder and no environment, downloads nothing and starts no process |
| L9 | `powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1`, then `scripts\windows\uninstall.ps1` | Uninstall removes the ProgID, versioned ProgID, CLSID, `formularly` and `.eqe` keys, the capabilities entries and the install folder; nothing is left running; a folder without `formularly.exe` and `scripts\windows` is refused and left untouched |

---

## 4. macOS (Apple Silicon and Intel)

The same checkout works on both processor types. Use the native application build for the processor; Office for Mac is universal.

### 4.1 Setup

1. Trust the certificate for the current user. macOS asks for the login keychain password:

   ```bash
   formularly office cert ensure
   formularly office cert trust
   ```

   The equivalent manual command is `security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db "$HOME/Library/Application Support/Formularly/certificates/localhost-cert.pem"`. To remove it later: `formularly office cert untrust`.
2. Sideload the manifests by copying them into each application's `wef` folder:

   ```bash
   sh scripts/office/sideload.sh install
   ```

   This writes `<Id>.manifest.xml` into `~/Library/Containers/com.microsoft.Word/Data/Documents/wef` and `~/Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef`. Check with `sh scripts/office/sideload.sh status`, remove with `uninstall`. Alternatively use Word/PowerPoint > **Insert > Add-ins > My Add-ins > Upload My Add-in** and pick the manifest file.
3. Start the service (see Local pre-flight), then quit and reopen Word/PowerPoint. The add-in appears under **Home > Add-ins** and its commands on the **Equations** tab.
4. Install the generated Office hooks and import the VBA projects for double-click, update and paste:

   ```bash
   packaging/macos/install-office.sh --app /Applications/Formularly.app
   ```

   The script copies `FormularlyWord.applescript` and `FormularlyClipboard.js` to `~/Library/Application Scripts/com.microsoft.Word/`, `FormularlyPowerPoint.applescript` and `FormularlyClipboard.js` to `~/Library/Application Scripts/com.microsoft.Powerpoint/`, and the VBA sources to `~/Library/Application Support/Formularly/Office/`. In Word for Mac import `Formularly.bas` and `FormularlyEvents.cls`, attach `FormularlyRibbon.xml` as the Office 2010 Custom UI part and save the template as `Formularly.dotm` in the Word Startup folder (`~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word`). In PowerPoint for Mac import `FormularlyPowerPoint.bas` and `FormularlyPowerPointEvents.cls`, attach `FormularlyPowerPointRibbon.xml`, save a `.ppam` add-in and load it from **Tools > PowerPoint Add-ins**. These hooks and the VBA projects are checked by generated-source and endpoint tests; they have not been executed in Word or PowerPoint for Mac.
4. If the add-in does not refresh after an update, quit the application and clear the cache: `rm -rf ~/Library/Containers/com.Microsoft.OsfWebHost/Data/*` and the two `wef` folders above (their contents only).

### 4.2 macOS cases

| Id | Action | Expected result |
|---|---|---|
| MW1 | Open Word for Mac, **Home > Add-ins** | Formularly add-in listed; **Equations** tab present after opening it; pane reports the Word host |
| MW2 | Insert a display equation with the LaTeX from W2 | Formularly's own equation inserted: vector picture drawn by Formularly with the payload (and the own OLE object in the package); not OMML and no content control |
| MW3 | Double-click a Formularly equation picture with the template loaded; also click a `formularly://equation/<id>` link or use **Load equation at cursor** in the pane | The template cancels Word's own double-click, calls `/api/automation/resolve-selection`, starts an editing session (`POST /api/ole/sessions`, editor at `?olesession=<id>`), and opens Formularly with the equation (panel or separate window per the setting); Word's equation editor does not open. A plain picture that is not a Formularly equation keeps Word's normal double-click |
| MW4 | In the Formularly window opened by MW3, edit the equation and choose **Update equation**, then save, close Word, reopen the file and open it again | Word replaces the picture, alternative text and `customXml` part in place with the same equation id and increased revision, keeping the picture box; after reopen the saved equation matches. Choosing **Cancel** instead leaves the picture unchanged |
| MW5 | Check inline baseline, display centring, 400% zoom and PDF export | Same result as W9/W10/W7 |
| MW6 | Switch opening behaviour between panel (A) and separate window (B) | The editing session link and double-click follow the setting and it persists |
| MW7 | `formularly validate saved.docx` and `formularly inspect saved.docx` | `"ok": true`, no errors; own equations listed |
| MW8 | `plutil -p /Applications/Formularly.app/Contents/Info.plist` | `CFBundleURLSchemes` contains `formularly`; `CFBundleDocumentTypes` contains `eqe`; `UTExportedTypeDeclarations` contains `com.formularly.equation` and `org.formularly.equation` |
| MW9 | Open a 0.1/0.2 OMML document with Formularly | Word equations convert to own equations as in W15 (grouping, `\mathrm{det}(A)`, chemistry `\ce{…}`); double-click opens the editing session as in MW3 |
| MW10 | Use the optional **Convert to Word equation** command on one equation | Only that equation becomes plain OMML; the others stay Formularly own equations |
| MW11 | Copy an equation in the Formularly editor on macOS, then press Command+V in Word without and with the template loaded; also copy ordinary text and press Command+V | With the template loaded, a Formularly pasteboard payload is inserted as an editable equation (picture with payload, alternative text anchor and `customXml` part); ordinary text and non-Formularly clips keep Word's normal paste. Without the template the picture/HTML fallback is pasted |
| MW12 | Select a Formularly equation picture and use **Edit Selected** / **Paste Equation** on the Formularly ribbon tab | **Edit Selected** runs the same editing session as MW3; **Paste Equation** inserts the Formularly clipboard payload at the cursor or reports that the clipboard holds no Formularly equation |
| MP1 | PowerPoint for Mac: **Home > Add-ins** shows Formularly; **Equations** tab; the VBA add-in shows the **Formularly** tab | Commands present; pane reports the PowerPoint host |
| MP2 | Insert as new equation slide | New slide with a Formularly own equation (`p:graphicFrame` + `p:oleObj progId="Formularly.Equation"` + picture fallback written by the service); not OMML |
| MP3 | Double-click a Formularly equation picture in PowerPoint for Mac with the add-in loaded; also click a `formularly://equation/<id>` link or use **Load metadata from selected shape** in the pane | The add-in cancels PowerPoint's own double-click, resolves the shape's `FEQ_ID`/`FEQ_REV` tags and presentation `customXml` part, starts an editing session and opens Formularly with the equation; a plain picture keeps PowerPoint's normal double-click |
| MP4 | In Formularly choose **Update equation**, save, close PowerPoint, reopen and double-click again | The picture, alternative text, tags and `customXml` part are replaced in place with the same id and increased revision; the picture box (left, top, width, height) is preserved. **Cancel** leaves the picture untouched |
| MP5 | Attach/load metadata, calculate selected shape | Same result as P5/P6 |
| MP6 | Open the saved `.pptx` without the add-in and export to PDF | Equation displays exactly as drawn |
| MP7 | Insert two numbered equations on slides and renumber | Numbers display `(1)` and `(2)` — never `26` |
| MP8 | Copy an equation in the Formularly editor on macOS, then use **Paste Equation** on the Formularly tab in PowerPoint; also paste ordinary content | **Paste Equation** inserts a Formularly equation picture at the centre of the current slide with `FEQ_ID`/`FEQ_REV` tags, alternative text and a presentation `customXml` part, or reports that the clipboard holds no Formularly equation; a plain paste still yields the picture |
| MX1 | Finder: double-click `examples/quadratic-formula.eqe` (or `open -a Formularly file.eqe`) | Formularly opens with the file loaded; the first time, choose Formularly in "Open With" and tick "Always Open With" |
| MX2 | Terminal: `open "formularly://"` | Formularly opens or focuses its running window |
| MX3 | `plutil -p /Applications/Formularly.app/Contents/Info.plist` | `CFBundleURLSchemes` contains `formularly`; `CFBundleDocumentTypes` contains `eqe`; UTIs `com.formularly.equation` and `org.formularly.equation` |
| MX4 | Gatekeeper on an unsigned development build: right-click > Open, or `xattr -dr com.apple.quarantine Formularly.app` | Application starts; record the route used |

---

## 5. Word and PowerPoint for the web (any system, including Linux)

The web apps run in the browser of the same computer as the local Formularly service. The manifests point at `https://localhost:8443`, so the service must be running locally and its certificate must be trusted in the browser. No Office installation is needed and this is the way to test on Linux.

### 5.1 Setup

1. Start the HTTPS service: `formularly serve --https --port 8443 --mcp-port 8765` (or the desktop app / launcher).
2. Trust the certificate in the browser:
   - Windows: `python scripts\office\office_cert.py trust`, restart the browser.
   - macOS: `formularly office cert trust`.
   - Linux: `formularly office cert trust` (needs `certutil` from `libnss3-tools`; adds the certificate to `~/.pki/nssdb`, which Chromium, Chrome and Edge use). Firefox keeps its own store: Settings > Privacy & Security > View Certificates > Authorities > Import > `~/.local/share/formularly/certificates/localhost-cert.pem`, tick "Trust this CA to identify websites".
   - A browser that shows a warning for `https://localhost:8443/api/health` will also refuse the add-in.
3. Open <https://www.office.com/> in that browser, sign in, and open Word or PowerPoint.
4. In Word: **Home > Add-ins > More Settings** (some builds label it **More Add-ins**), then **Upload My Add-in**, **Browse** to `office/word-addin/manifest.xml`, **Upload**. The manifest is stored in the browser's local storage for this site.
5. In PowerPoint: open a presentation, **Home > Add-ins > More Settings > Upload My Add-in**, choose `office/powerpoint-addin/manifest.xml`.
6. The **Equations** tab and its commands appear on the ribbon. The pane badge shows the host name (not "preview mode").

Re-upload the manifest after clearing site data or switching browsers.

### 5.2 Web cases

The web host checks below require a real Microsoft 365 Word or PowerPoint for the web session. They have not been run in a real web Office session in this build; record the exact messages and browser/Office build with each result. The local mock-host browser check covers the pane wiring, payload carriers and metadata storage, not the real Office host.

| Id | Action | Expected result |
|---|---|---|
| WW1 | Word for the web: upload the Word manifest | **Equations** tab with the three commands; pane opens and shows the Word host and platform on the badge |
| WW2 | Insert the equation from W2 in Word for the web | The pane calls `/api/export/png` and inserts Formularly's high-DPI PNG picture carrier through `insertInlinePictureFromBase64`: the picture carries `formularly.equation` in its `iTXt` chunk, alt text `Formularly equation <id> rev <n>`, title `Formularly equation` and a centred display paragraph where the host exposes paragraph alignment. The pane writes the AST, LaTeX and revision to a document customXmlPart in namespace `urn:eqe:equation:v1:<id>`. Not OMML and no content control; Word for the web does not embed an OLE object, so the package holds the picture and metadata instead. If Word rejects `insertInlinePictureFromBase64` or strips the custom XML part, record the exact message |
| WW3 | Select the equation in Word for the web and press **Load equation at cursor** (or click a `formularly://` hyperlink on it) | The pane reads the equation id from the selection OOXML alt text (`wp:docPr descr`, VML `o:title` or an anchor), restores the AST and LaTeX from the custom XML part (or the `<feq:equations>` store, or the selected PNG payload chunk when alt text is missing) and reports the id and revision. A plain double-click on the picture does nothing in the browser host and is expected to do nothing |
| WW4 | Change the LaTeX in the pane, press **Update in place**, wait for the document to save, reload the browser tab, select the equation again and load it | The pane calls `/api/export/png` with the same equation id and the next revision, replaces the picture, updates the alt text to the new revision and updates the same custom XML part. The revision increases; after reload the selection alt text and custom XML still restore the edit |
| WW5 | Open the document in a browser without the add-in (or a private window) | Equation shows as drawn; print/PDF matches |
| WW6 | Switch opening behaviour between panel (A) and separate window (B), then open the equation from **Open in Formularly** or a link | The open follows the setting; a picture double-click in the browser does nothing |
| WW7 | Insert a second equation, copy and paste the first, renumber | The equations remain Formularly pictures with payloads; the pasted picture keeps the PNG payload and alt text (Word duplicates the id on paste; re-key duplicate equations with the package tools if both copies will be edited independently) |
| WW8 | Word for the web: insert into a document that already has equations from 0.2 | Existing equations convert to Formularly own equations when opened with Formularly; chemistry and grouping preserved. Record whether Word for the web keeps the converted OLE object as a picture |
| WW9 | Convert a document with an `Equation.DSMT4` equation through the local service | The equation becomes a Formularly own equation; content preserved |
| WW10 | Download the web-edited `.docx` from OneDrive to a desktop and open it in Word desktop | The PNG picture displays and prints; the alt text and `customXml/itemN.xml` carry the equation id, revision, AST and LaTeX; loading it in the Word desktop pane restores the equation. Record any host rewrite of the custom XML part or picture chunks |
| WP1 | PowerPoint for the web: upload the PowerPoint manifest | **Equations** tab present; pane shows the PowerPoint host and platform |
| WP2 | **Insert as new equation slide** | The pane calls `/api/export/pptx` and inserts a one-slide own-equation deck with `insertSlidesFromBase64` (PowerPointApi 1.2). When PowerPointApi 1.6 is available the slide is inserted after the selected slide; otherwise Office.js inserts it at the beginning. The slide contains the `p:graphicFrame`/`p:oleObj progId="Formularly.Equation"` frame with a `p:pic` fallback, `ppt/embeddings/oleObjectN.bin`, `FEQ_ID`/`FEQ_REV`/`FEQ_HASH`/`FEQ_KIND` shape tags referenced from the frame, and no `a14:m` or content control. Where PowerPointApi 1.7 is available the pane also writes a presentation customXmlPart in namespace `urn:eqe:equation:v1:<id>`; the pane status confirms whether the metadata was stored |
| WP3 | Select the equation shape and press **Load metadata from selected shape** (or click a `formularly://` hyperlink on the shape) | The pane reads the id and revision from `FEQ_ID`/`FEQ_REV` (or the `Formularly Equation <id>` shape name), restores the AST and LaTeX from the shape customXmlPart or the presentation customXmlPart, and reports the revision and source. On a host without PowerPointApi 1.7 where only tags exist, the pane says plainly that no JSON AST is stored instead of showing an empty equation |
| WP4 | Edit the LaTeX, then insert it as a new slide or update the deck in place with `formularly update deck.pptx --id ID --latex TEX`, wait for autosave, reload the deck | The new or updated equation is a Formularly own equation with the new revision; PowerPoint has no in-place shape OOXML API, so inserting a new slide and updating the package are the supported edit outputs |
| WP5 | Select a shape with equation tags (or a plain shape), press **Attach JSON metadata to selected shape**, reload the deck, select the shape and load metadata | Plain shape: metadata is written and the revision starts at 1. Existing equation shape: the same id is kept, `FEQ_REV` and the customXmlPart revisions increase by 1, and loading restores the same LaTeX and AST. Where PowerPointApi 1.7 is unavailable only the shape tags are written and the pane says so |
| WP6 | Open the deck in a private window without the add-in; export PDF | Equation displays exactly as drawn |
| WP7 | Insert two numbered equations on slides and renumber | Numbers display `(1)` and `(2)` — never `26` |
| WP8 | Open the deck on a host without PowerPointApi 1.7 and press **Insert as new equation slide** | The slide is inserted with the own equation frame and shape tags; the pane reports that presentation custom XML is unavailable and that the shape must be selected and given metadata or the package editor used. No false claim of stored metadata |

Notes for the web hosts:

- A browser host cannot launch an external program from a double-click on a picture (no OLE server and no custom URL scheme from the canvas). The edit entry point is the add-in pane: select the equation, press **Load equation at cursor** in Word (or **Load metadata from selected shape** in PowerPoint), edit the LaTeX and press **Update in place** in Word; in PowerPoint insert the edited equation as a new slide, or update the deck in place with `formularly update deck.pptx --id ID --latex TEX`.
- Word for the web does not embed OLE objects. The Word pane requests `picture: "png"` and inserts the PNG carrier with `insertInlinePictureFromBase64`; the PNG carries `iTXt formularly.equation` and `tEXt formularly.metrics`, the picture alt text carries the equation id and revision, and the document customXmlPart holds the AST and LaTeX. This is the exact web host limit; the desktop Word path still inserts the own OLE object and vector EMF/WMF picture.
- Word for the web can rewrite or reject complex embedded content. Record the exact message if the host refuses a request or strips alt text or the custom XML part, and check whether the picture still displays and prints.
- PowerPoint on the web supports `insertSlidesFromBase64` through PowerPointApi 1.2, selection APIs through 1.6 and custom XML parts through 1.7; if a command is unavailable, the pane reports the missing capability and the browser/Office version should be updated or the desktop path used.
- PowerPoint for the web edits an existing equation through the local service's package writer (`formularly update` or the Formularly app) or by inserting a new equation slide; the pane sends the new payload and stores metadata where PowerPointApi 1.7 is available.
- Real Microsoft 365 web sessions were not available for this build. The local evidence is the Node mock-host tests and `tests/e2e/test_office_taskpane_mockhost.py`; mark the real web rows not run until they have been executed and their messages recorded.

## 6. Reading and printing without Formularly (all systems)

| Id | Action | Windows 11 | macOS | Web (any system) | Linux |
|---|---|---|---|---|---|
| R1 | Copy a saved `.docx`/`.pptx` to a computer without Formularly; open and print to PDF | Equations visible, identical to the Formularly view, sharp in the PDF | Same | Same | Same (Word/PowerPoint for the web in a browser) |
| R2 | Open the same file in Word/PowerPoint for the web without the add-in | Same result | Same | Same | Same |
| R3 | Open the file in Word/PowerPoint with the add-in disabled | Same result; the equation is not tied to the add-in being loaded | Same | Same | Same |
| R4 | Inspect the package: every equation is an own object (Word `w:object` + VML + `o:OLEObject`, or DrawingML with SVG blip; PowerPoint `p:graphicFrame`/`p:oleObj`) with an EMF/WMF (or SVG/PNG) picture carrying the payload; no OMML/`a14:m` and no content control unless the optional **Convert to Word equation** command was used | Pass | Pass (same package written by the local service) | Pass | Pass |

---

## 7. Recording results

Copy this table into your notes and fill it in for each computer. Use `not run` where a case does not apply to the system.

| Case | Windows 11 | macOS (version/chip) | Web (browser) | Notes / evidence |
|---|---|---|---|---|
| Pre-flight `formularly --version`, `selftest`, `validate examples/` | | | | |
| Pre-flight `scripts/office/office_doctor.py` (pass/fail/warn counts) | | | | |
| W1–W21 Word | | | | |
| P1–P14 PowerPoint | | | | |
| L1–L9 links, files, installer | | | | |
| MW1–MW10 / MP1–MP7 / MX1–MX4 macOS | | | | |
| WW1–WW10 / WP1–WP8 web (real session) | not run | not run | | |
| W22 32-bit Office Word/PowerPoint | | n/a | n/a | n/a |
| W23 Protected View with machine-wide class | | n/a | n/a | n/a |
| W24 disconnected editor message | | n/a | n/a | n/a |
| Local mock-host check `tests/e2e/test_office_taskpane_mockhost.py` | pass | pass | pass | pass |
| R1–R4 readers and print | | | | |

Keep as evidence:

- the saved test files (`.docx`, `.pptx`, `.eqe`) and their `formularly inspect` JSON;
- the JSON report from `formularly office doctor --json` (and `--https` when used);
- screenshots of the ribbon, the Formularly panel/window and any error dialog;
- exact application versions: Word/PowerPoint **File > Account > About** (Windows/macOS), Windows build (`winver`), macOS version, browser version;
- the exact text of any error message, with the case id.

---

## 8. Troubleshooting

| Symptom | What to check |
|---|---|
| Word shows "The server application, source file, or item cannot be found" on double-click | The OLE registration is missing or has the wrong shape. Run `scripts\windows\verify.ps1`; query `HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\LocalServer32` with `/ve` (it must be the subkey's default value, not a named value), and check `Formularly.Equation\CLSID` is a subkey with the CLSID as its default value. Re-run `scripts\windows\install.ps1` after stopping Word. |
| Double-click opens Word's or PowerPoint's equation editor | The equation is not a Formularly own object — it is native OMML/`a14:m`, or a content control was used. Run `formularly validate` on the file and check `formularly inspect`; re-insert the equation with Formularly. The optional **Convert to Word equation** command produces OMML on purpose. |
| Equation shows a blank box, or a low-resolution picture | The vector picture part is missing or not referenced. Check `word/media/eqe_<id>.emf`/`.wmf` (or `ppt/media/…`) exists and that `v:imagedata`/`a:blip` resolves to it; run `formularly validate` and `formularly reconcile`. |
| Pane is blank or shows "preview mode" inside Word | The pane is not being hosted by Office. Check the manifest was uploaded from the right path and that the server is running at `https://localhost:8443`. |
| Certificate warning, or the pane fails with a network error | Trust the `localhost-cert.pem` in the per-user certificate folder (see Local pre-flight); check `https://localhost:8443/api/health` in the browser; restart Word/PowerPoint/browser; make sure the manifest port (8443) matches the server port. |
| "Add-in Error" / "Sorry, we couldn't load the add-in" | Server not running or certificate not trusted; stale Office cache. Close Office and clear `%LOCALAPPDATA%\Microsoft\Office\16.0\Wef\` (Windows) or the two `wef` folders (macOS), then restart. |
| Formularly tab does not appear | Manifest not registered or registered for the wrong app; restart Word/PowerPoint; run `sideload.ps1 status` / `sideload.sh status`; check the manifest `<Hosts>` element (Document for Word, Presentation for PowerPoint); confirm the manifest Version matches the build. |
| "Upload My Add-in" is missing | Your Microsoft 365 tenant may block sideloading. Use the shared folder catalog (Windows) or ask the administrator to allow sideloading / deploy through Integrated Apps. |
| Add-in works in Word but not PowerPoint (or the reverse) | Each host needs its own manifest (`office/word-addin/manifest.xml`, `office/powerpoint-addin/manifest.xml`); upload both. |
| Word on Mac does not list the add-in | Confirm `<Id>.manifest.xml` is in `~/Library/Containers/com.microsoft.Word/Data/Documents/wef`; quit Word completely (Cmd+Q) and reopen; the folder is hidden in Finder — use Cmd+Shift+G to reach it. |
| Word on Mac double-click does not start an OLE server | Expected: Word for Mac does not host third-party OLE servers. Use the add-in pane's Edit/Open command, a `formularly://` link or the generated AppleScript/VBA helper; the picture still displays and prints. |
| Web: add-in disappears after closing the browser | The manifest lives in the browser's local storage; upload it again in that browser. |
| Word for the web: no OLE object after insert | Expected: Word for the web does not embed OLE objects. The pane inserts the PNG picture carrier with payload chunks, alt text and a document customXmlPart; the desktop path keeps the own OLE object. |
| PowerPoint for the web: "no JSON AST is stored" or "PowerPointApi 1.7 is not available" | The host lacks shape/presentation custom XML parts (PowerPointApi 1.7). The id and revision in shape tags still load; use a current browser/Office build, attach metadata on a host with 1.7, or edit the package with the local service. |
| Web: commands are missing in PowerPoint | Older builds lack `insertSlidesFromBase64` (PowerPointApi 1.2); use an up-to-date browser/Office build. |
| PowerPoint shows a number like `26` instead of `(2)` | The number was written as a raw field code or field result. Run `formularly renumber` on the deck; the equation number is literal text from the numbering template `({n})`. |
| Integral limits appear below the sign with a stray minus above | The equation was rendered by a reader or a stale picture, not by Formularly's current layout. Re-render with `formularly format FILE --regenerate` and check the stored LaTeX is `\int_{-\infty}^{\infty}`. |
| PowerShell refuses to run the script | Use `powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 status`. |
| `office_doctor.py` reports "version matches" failure | The manifests and the application version disagree — rebuild or update all files together; `--expect-version X.Y.Z.W` overrides the comparison for a test build. |
| Equations look simplified or boxes are editable in Word | A Formularly equation was saved as a plain Word equation (for example with the optional **Convert to Word equation** command); reinsert it with Formularly. |

---

## 9. Cleanup

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 uninstall
powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall.ps1
formularly office cert untrust
```

Close Word and PowerPoint first; remove `%LOCALAPPDATA%\Microsoft\Office\16.0\Wef\*` if you want a completely clean add-in cache.

macOS:

```bash
sh scripts/office/sideload.sh uninstall
rm -rf /Applications/Formularly.app
formularly office cert untrust
```

Web: open the Office Add-ins dialog (**Home > Add-ins > More Settings**), find Formularly under **My Add-ins** and remove it; clearing the site data for office.com also removes sideloaded manifests.

Linux: `sh scripts/office/sideload.sh uninstall` removes the staged manifests; `formularly office cert untrust` removes the NSS entry.

---

## 10. References

Microsoft documents the host-side procedures; the checks above follow them:

- Sideload Office Add-ins on the web: <https://learn.microsoft.com/en-us/office/dev/add-ins/testing/sideload-office-add-ins-for-testing>
- Sideload Office Add-ins on Mac (the `wef` folder): <https://learn.microsoft.com/en-us/office/dev/add-ins/testing/sideload-an-office-add-in-on-mac>
- Sideload Office Add-ins on Windows from a network share (shared folder catalog, Trust Center and registry): see Microsoft Learn, Office Add-ins testing guidance.
- Clear the Office cache (Windows and macOS paths): <https://learn.microsoft.com/en-us/office/dev/add-ins/testing/clear-cache>
- Test and debug Office Add-ins (cross-platform testing guidance): <https://learn.microsoft.com/en-us/office/dev/add-ins/testing/test-debug-office-add-ins>
