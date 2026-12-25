# Opening checks on real Word and PowerPoint

The automated suites run on any system and check packages, registration artifacts, IPC and HTTP behaviour. This plan lists the click-through checks that need a machine with Microsoft Word and PowerPoint installed. The complete case list, with ids and expected results per system, is [TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md); this companion is the short form for opening behaviour.

Record for each row: pass/fail, the application version, the application bitness (32/64) and the Windows or macOS version.

**Normal-start rule.** Every Windows check starts Word and PowerPoint the way a user starts them: from the Start menu, or by opening a document in File Explorer. Never from a script, a test harness, a shell, `New-Object -ComObject` or a process inside a job object — such a Word starts the object server itself and hides registration faults. Record how each host was started.

Also run the three extra Windows checks in A8–A10: **32-bit Office** started normally, **Protected View** with the machine-wide class, and the **disconnected editor** message. The exact case rows are W22–W24 in [TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md).

## A. Windows 11 with Microsoft 365 (Word and PowerPoint)

### A1. Install and register

1. Build or install Formularly for the current user (no administrator rights):

   ```powershell
   formularly --version
   powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
   powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1
   ```

   `--version` prints `0.4.1.0`. `verify.ps1` reports every OLE class entry as present.

2. Confirm the registration. Every query below must show the value as the `(Default)` of the **subkey** (use `/ve`), not as a named value:

   ```powershell
   reg query "HKCU\Software\Classes\Formularly.Equation\CLSID" /ve
   reg query "HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\LocalServer32" /ve
   reg query "HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\ProgID" /ve
   reg query "HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\InProcHandler32" /ve
   reg query "HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\Verb\0" /ve
   reg query "HKCU\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\Verb\1" /ve
   reg query "HKCU\Software\Classes\Formularly.Equation\Protocol\StdFileEditing\Server" /ve
   reg query "HKCU\Software\Classes\formularly\shell\open\command" /ve
   reg query "HKCU\Software\Classes\.eqe" /ve
   ```

   Expected: `CLSID` = `{14209B92-0A1B-571E-AF61-84383679BB38}`, `LocalServer32` = `"<path>\formularly.exe"`, `ProgID` = `Formularly.Equation`, `InProcHandler32` = `ole32.dll`, `Verb\0` = `&Open,0,2`, `Verb\1` = `&Edit,0,2`, `Protocol\StdFileEditing\Server` = `"<path>\formularly.exe"`, the URL command contains `--open-url "%1"`, and `.eqe` is `Formularly.EquationFile`.

3. Start the local service and leave it running:

   ```powershell
   formularly serve --https --port 8443 --mcp-port 8765
   ```

4. Check the protocol from Start > Run or a browser address bar:

   ```
   formularly://equation/eq_TESTEQUATION01?rev=1&mode=panel
   ```

   Expected: Formularly starts (or focuses the running window), loads the equation, and `%APPDATA%\Formularly\settings.json` keeps the chosen mode.

### A2. Insert, double-click, edit, save in Word

1. In Word, set the opening mode to `panel` (in Formularly's settings) and insert a Formularly equation through the add-in command (or Insert > Object > Formularly Equation). Use an equation with a fraction, a square root, a matrix with partition lines and a chemistry reaction so that Word's own equation engine would simplify or omit parts of it.
2. Save the document, close Word, reopen the document, and run:

   ```powershell
   formularly validate saved.docx
   formularly inspect saved.docx
   ```

   Expected: `"ok": true`, no errors; `inspect` lists the equation with its id, revision, picture (`image/x-emf` or `image/x-wmf`) and embedded object. In `word/document.xml` the equation run has `w:object`, VML `v:shape`/`v:imagedata` and `o:OLEObject Type="Embed" ProgID="Formularly.Equation"` pointing at `word/embeddings/eqe_<id>.bin`; `word/media/eqe_<id>.emf` or `.wmf` exists; there is no `m:oMath` and no `w:sdt` around the equation.
3. Confirm the equation is displayed as Formularly drew it (sharp at 200 % zoom and in Print Preview) and that the picture carries the Formularly payload.
4. Double-click the equation. Expected: Formularly comes to the front with that equation loaded in the side panel; the Word equation editor does not open; no "server application, source file, or item cannot be found" dialog appears and Word does not wait before Formularly starts.
5. Change the equation in Formularly, save it in Formularly, close the panel or return to Word. Expected: the picture updates in place, the revision increases in the object stream and `customXml/itemN.xml`, and the document shows the new equation.
6. Save in Word, close Word, reopen, and double-click again. Expected: the full equation is intact (no simplification; matrix partition lines, chemistry structures and operator grouping preserved).
7. Switch the mode to `window` and double-click again. Expected: a separate Formularly window opens instead of the side panel.
8. Insert a second numbered display equation and a cross-reference; renumber. Expected: display equations are centred, the number displays `(1)`/`(2)` on the right tab stop and the reference follows a renumber.

### A3. Double-click, edit, save in PowerPoint

1. Open a presentation, insert a Formularly equation on a slide through the add-in command, save, close and reopen PowerPoint.
2. Inspect the saved deck:

   ```powershell
   formularly validate saved.pptx
   ```

   Expected: `"ok": true`; the slide contains `p:graphicFrame` → `a:graphicData` URI `http://schemas.openxmlformats.org/presentationml/2006/ole` → `mc:AlternateContent` Choice/Fallback `p:oleObj progId="Formularly.Equation"` with `<p:embed/>`; `ppt/embeddings/eqe_<id>.bin` and `ppt/media/eqe_<id>.emf` or `.wmf` exist; no `a14:m` and no picture-only slide.
3. Double-click the equation frame. Expected: the same behaviour as Word — Formularly opens with the equation, and the PowerPoint equation editor does not open.
4. Edit and save; confirm the size and position on the slide are unchanged and the picture is sharp when the slide is shown at full screen.
5. Insert two numbered equations and renumber. Expected: the numbers display `(1)` and `(2)` — never `26` or a raw field code.
6. Save, reopen the presentation, and double-click again. Expected: the edited equation loads; no duplicate slides are created.

### A4. Links, markers and the add-in path

1. Click a `formularly://open?token=...` hyperlink on a shape. Expected: Formularly focuses the existing window and loads the equation.
2. Click the same link a second time. Expected: it is refused as already used (the app shows a message; the HTTP API answers 410). Mint a fresh link for a second open.
3. Select an equation in Word and run the add-in command that opens it. Expected: the add-in pane loads the equation (panel mode) or a browser window opens at `https://localhost:8443/#open=...` (window mode).
4. While Formularly is closed, click a link. Expected: Formularly starts, opens the equation, and the pending list is empty after the equation loads.

### A5. Copy/paste and second document

1. Copy an equation in Word and paste it into a second Word document.
2. Double-click the pasted equation. Expected: it opens in Formularly; saving updates the copy in the second document with a new id and revision 1.
3. Paste into PowerPoint and double-click there. Expected: the same own-equation exchange.

### A6. Failure checks

1. Edit a link token by one character and open it. Expected: refused (`bad_signature`), no equation loaded.
2. Wait longer than the token lifetime (15 minutes by default) and open an unused link. Expected: refused as expired.
3. Open a `javascript:` or `file:` URL through the handler. Expected: refused; nothing runs.
4. Stop Formularly and open a link with `--no-start`. Expected: exit status 3, no server started.

### A7. Cleanup

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall.ps1
reg query HKCU\Software\Classes\Formularly.Equation
```

Expected: the query reports that the key was not found, and `HKCU\Software\RegisteredApplications` still contains any other entries.

### A8. 32-bit Office on 64-bit Windows 11

1. Install **32-bit** Microsoft 365 Word and PowerPoint on the 64-bit Windows 11 test PC (the Office build itself is 32-bit; Windows is 64-bit). Start Word and PowerPoint normally from the Start menu or File Explorer.
2. Repeat the Word insert, save, close, reopen, double-click, edit, update and save checks from A2 and the PowerPoint checks from A3. Expected: the out-of-process `Formularly.Equation` server is independent of Office bitness, so all steps behave as in 64-bit Office.
3. Open a 64-bit PowerShell and a 32-bit PowerShell (`%SystemRoot%\SysWOW64\WindowsPowerShell\v1.0\powershell.exe`) and run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\check-ole.ps1 -Json
   powershell -ExecutionPolicy Bypass -File scripts\windows\check-word.ps1 -Document .\saved.docx -Json
   ```

   Expected: `check-ole.ps1` reports the class present in the native view and the `WOW6432Node` view (both `HKLM` and `HKCU` for the scope in use), and `CLSIDFromProgID`, `ProgIDFromCLSID`, `CoGetClassObject` and `CoCreateInstance` succeed from both process bitnesses. `verify.ps1` (or `-MachineWide`) reports the class and ProgID in both views. `check-word.ps1` reports `OLEFormat.ProgID = Formularly.Equation` for the equation shapes.

### A9. Protected View with the machine-wide class

1. Install machine-wide from an elevated PowerShell window (`scripts\windows\install.ps1 -MachineWide`, or the MSI). Confirm with `scripts\windows\verify.ps1 -MachineWide` and `scripts\windows\check-ole.ps1 -Json` that `HKLM\Software\Classes` and `HKLM\Software\Classes\WOW6432Node` hold the class and ProgID, and that no per-user `HKCU` copy remains.
2. Save a test document with a Formularly equation, copy it through a browser download so it carries the Mark of the Web, and open it from File Explorer without unblocking it. Word opens it in **Protected View** (yellow bar). Run `scripts\windows\check-word.ps1 -Document .\downloaded.docx` while it is in Protected View. Expected: `protected view: yes` and the Enable Editing instruction in the report.
3. Try to double-click the equation in Protected View. Expected: nothing opens; no Formularly process starts and no error dialog blames the registration. Open the Word add-in pane: add-ins do not run while the document is in Protected View.
4. Click **Enable Editing** (or File → Info → Enable Editing), then double-click the equation. Expected: Formularly opens with the equation loaded. Re-run `check-word.ps1 -EnableEditing -Document .\downloaded.docx` and confirm the shapes read `Formularly.Equation`. The machine-wide class does not change the Protected View rule: the verb stays blocked until Enable Editing is clicked.

### A10. Disconnected editor message

1. Open an equation in Formularly through the OLE object in Word (or PowerPoint) and leave the editor window open.
2. Stop the local Formularly service (or remove the editing session folder), then return to the editor window and click **Update equation**.
3. Expected: the editor shows the plain message **"The document is no longer connected. Your edit was not sent — save or copy the equation to keep it, then close this window."**; **Save equation** and **Copy equation** still work; **Update equation** is disabled; the address bar keeps no session parameter; no raw "Failed to fetch" text or active Update button appears. A session response of 404 or 410 shows the same state; an unrelated 500 error keeps Update enabled and names the failure.

## B. macOS (Apple Silicon and Intel)

1. Build the universal bundle (`arm64` + `x86_64`), merge `Info.plist` with `merge_info_plist`, add `OpenURLHandler.swift` to the app target and place `formularly-open` in `Contents/MacOS/`.
2. Run:

   ```sh
   ./register-macos.sh /Applications/Formularly.app
   /usr/bin/plutil -lint /Applications/Formularly.app/Contents/Info.plist
   ```

3. Check the URL scheme:

   ```sh
   open "formularly://equation/eq_TESTEQUATION01?rev=1&mode=panel"
   ```

   Expected: the app opens or focuses, the equation loads, and a second call focuses the same window (single instance). Repeat on both an Apple Silicon and an Intel Mac.
4. Install the Office hooks and VBA sources:

   ```sh
   packaging/macos/install-office.sh --app /Applications/Formularly.app
   ```

   Expected: `FormularlyWord.applescript` and `FormularlyClipboard.js` are in `~/Library/Application Scripts/com.microsoft.Word/`, `FormularlyPowerPoint.applescript` and `FormularlyClipboard.js` in `~/Library/Application Scripts/com.microsoft.Powerpoint/`, and the VBA projects in `~/Library/Application Support/Formularly/Office/`. Import the Word modules into a `Formularly.dotm` template in the Word Startup folder and the PowerPoint modules into a `.ppam` add-in loaded from **Tools > PowerPoint Add-ins**. These hooks have not been executed in Office for Mac.
5. In Word for Mac insert a Formularly equation through the add-in pane, then double-click the picture. Expected: the template cancels Word's own double-click, opens Formularly in an editing session (panel or separate window per the setting), and after **Update equation** the picture, alternative text and `customXml` part are rewritten in place (same id, increased revision); **Cancel** leaves it unchanged. Repeat with an ordinary picture: Word's normal double-click is kept.
6. In Word for Mac copy an equation in the Formularly editor and press Command+V, then copy ordinary text and press Command+V. Expected: the Formularly equation is inserted as an editable equation; ordinary text uses Word's normal paste. Also try **Paste Equation** on the Formularly tab.
7. In PowerPoint for Mac double-click a Formularly equation picture; after **Update equation** the picture, tags (`FEQ_ID`/`FEQ_REV`), alternative text and presentation `customXml` part are replaced in place with the same position and size. Use **Paste Equation** on the Formularly tab after copying an equation in Formularly. Repeat with an ordinary picture or text.
8. Click a `formularly://` hyperlink in Word for Mac (or open the link with `open`). Expected: Formularly opens or focuses and loads the equation; the Word equation editor does not open.
9. Select a Formularly equation picture in Word for Mac and use the add-in pane to open it (or click its `formularly://` link). Expected: the equation loads in the pane or a separate window per setting.
10. Open an `.eqe` file in Finder. Expected: the app receives `application(_:openFile:)` and loads the equation.
11. Save, close and reopen the document; repeat the open check.

## C. Word and PowerPoint for the web

Real Microsoft 365 Word and PowerPoint for the web were not available for this build, so the group below has not been run in a real web Office session. Record the browser and Office build with every result and copy the exact message for anything that fails. The local mock-host check `tests/e2e/test_office_taskpane_mockhost.py` drives the same pane pages in Chromium with a mock Office.js host and the local service.

1. Start the local service with HTTPS and open the add-in pane in Word for the web (on Windows, macOS or Linux). The pane badge shows `Word · OfficeOnline`.
2. Insert an equation through the pane. Expected: Word for the web does not embed OLE objects, so the pane inserts Formularly's PNG picture carrier with the payload in `iTXt formularly.equation`, alt text `Formularly equation <id> rev <n>`, title `Formularly equation`, a centred display paragraph where the host exposes paragraph alignment, and a document customXmlPart in namespace `urn:eqe:equation:v1:<id>` holding the AST, LaTeX and revision. No OMML and no content control. If the host refuses the insertion or strips the custom XML part, record the exact message.
3. Select the equation in the document and press **Load equation at cursor** (a plain double-click on the picture cannot launch an external program in the browser). Expected: the pane reads the id from the selection OOXML alt text and restores AST and LaTeX from the custom XML part (or the `<feq:equations>` store, or the PNG payload chunk when alt text is missing).
4. Edit the LaTeX and press **Update in place**; wait for the document to save, reload the browser tab, select the equation again and load it. Expected: the picture is replaced, the same equation id keeps its identity, the alt text and custom XML revision increase, and the edit persists after reload.
5. Choose open in `window` mode from **Open in Formularly**. Expected: a new browser tab opens at `https://localhost:8443/#open=<token>`, the token disappears from the address bar, and the equation is shown.
6. Reload the tab. Expected: the equation stays loaded from the editor state; the consumed token cannot be replayed.
7. Download the saved `.docx` from OneDrive and open it in Word desktop. Expected: the PNG picture displays and prints; the alt text and `customXml/itemN.xml` still carry the id, revision, AST and LaTeX; loading it through the desktop pane restores the equation.
8. In PowerPoint for the web, open a presentation, select a slide and press **Insert as new equation slide**. Expected: a new slide is inserted after the selected slide when PowerPointApi 1.6 is available (otherwise at the beginning), holding the `p:graphicFrame`/`p:oleObj progId="Formularly.Equation"` frame, `p:pic` fallback, `ppt/embeddings` object and `FEQ_*` shape tags; where PowerPointApi 1.7 is available a presentation customXmlPart in namespace `urn:eqe:equation:v1:<id>` holds the metadata. No `a14:m` and no content control.
9. Select the equation shape, change the LaTeX, press **Attach JSON metadata to selected shape**, reload the deck, select the shape and press **Load metadata from selected shape**. Expected: the same id is kept, `FEQ_REV` and the custom XML revision increase, and loading restores the same LaTeX and AST. On a host without PowerPointApi 1.7 the pane writes shape tags only and reports that presentation custom XML is unavailable.
10. Stop the local service and repeat an open or insert. Expected: a clear message naming the local service is shown; the pane does not load a stale or empty equation or claim to have stored metadata.

## D. Linux desktop

1. Run `packaging/linux/install.sh`.
2. Verify the handler:

   ```sh
   xdg-mime query default x-scheme-handler/formularly
   xdg-mime query default application/vnd.formularly.equation+json
   ```

   Expected: both print `formularly-url-handler.desktop`.
3. Open a `formularly://` link from a browser and an `.eqe` file from the file manager. Expected: `formularly open <url>` / `formularly open <file>` runs, the browser app opens at `#open=<token>`, the equation loads, and the token is consumed once.
4. Run the same web-add-in checks as in group C from a browser on Linux.

## E. Results table

| Check | Windows Word | Windows PowerPoint | macOS Word | macOS PowerPoint | Web Word | Web PowerPoint | Linux |
|---|---|---|---|---|---|---|---|
| A1 install + registration check | | | | | | | |
| A8 32-bit Office Word/PowerPoint | | | n/a | n/a | n/a | n/a | n/a |
| A9 Protected View with machine-wide class | | | n/a | n/a | n/a | n/a | n/a |
| A10 disconnected editor message | | | | | n/a (add-in message) | n/a (add-in message) | n/a |
| Equation stored as own OLE object + vector picture | | | | | picture carrier (no OLE) | own equation slide + tags | n/a |
| Web pane metadata load/update (real session) | n/a | n/a | n/a | n/a | | | n/a |
| Double-click opens Formularly | | | VBA WindowBeforeDoubleClick (not yet run) | VBA WindowBeforeDoubleClick (not yet run) | n/a (pane action) | n/a (pane action) | n/a |
| Edit + save updates picture and revision | | | | | | | |
| Panel mode | | | | | | | |
| Window mode | | | | | | | |
| Display centred, inline on baseline | | | | | | | |
| Numbering `(1)`, `(2)` and cross-references | | | | | | | |
| Already-used link refused | | | | | | | |
| Expired link refused | | | | | | | |
| Copied equation reopens | | | | | | | |
| Uninstall leaves no keys | | | | | | | |
