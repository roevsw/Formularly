# Troubleshooting

Each entry lists the message or symptom you see, what causes it, and the fix. Commands assume the installed `formularly` command is on your `PATH`; from a source checkout use `./target/release/formularly` on macOS and Linux and `target\release\formularly.exe` on Windows.

## Starting Formularly

### `Address already in use` / `OSError: [Errno 98]` / `OSError: [Errno 48]` / `[WinError 10048]`

The port is already in use, usually by a Formularly instance that is still running.

- Reuse the running instance at `http://127.0.0.1:8000/`, or
- start on another port: `formularly serve --port 8010 --open`, or
- let the system pick a free port: `formularly serve --port 0 --open`, or
- find and stop the old process (Windows: `netstat -ano | findstr :8000` then `taskkill /PID <pid> /F`; macOS and Linux: `lsof -i :8000`).

An explicit `--port` that is occupied stops with an error naming the port. An already running instance receives files and `formularly://` links through `formularly open <file-or-link>`, which starts a new service only when none is running. On Windows the installed `formularly` command and the `.eqe` association use the same mechanism.

### `formularly: command not found` / `'formularly' is not recognized as an internal or external command`

The application folder is not on your `PATH`, or the current terminal still has the old `PATH`.

- Open a new terminal window so the updated `PATH` is read.
- On Windows the installer adds `%LOCALAPPDATA%\Programs\Formularly\bin` to the user `PATH`; you can also run `%LOCALAPPDATA%\Programs\Formularly\formularly.exe` directly.
- On macOS the command is the bundle entry point at `/Applications/Formularly.app/Contents/MacOS/Formularly`; add a link on your `PATH` (see [INSTALL.md](INSTALL.md)), or run `packaging/macos/Formularly.command` in a source checkout.
- On Linux the installer and the `.deb` place the command in `~/.local/bin` or `/usr/bin`; make sure that folder is on your `PATH`.

### Windows: `Windows protected your PC` or a SmartScreen warning

The publisher is new, so SmartScreen asks for confirmation. Choose **More info → Run anyway**, or verify the download against `SHA256SUMS` first (see [OFFLINE-INSTALL.md](OFFLINE-INSTALL.md)). The installer needs no administrator rights.

### macOS: `"Formularly" cannot be opened because the developer cannot be verified`

The download carries a quarantine flag, or the build is unsigned. Right-click `Formularly.app` and choose **Open**, or clear the flag:

```bash
xattr -dr com.apple.quarantine /Applications/Formularly.app
```

### macOS: `Bad CPU type in executable`

The release bundle is universal and runs on Apple Silicon and Intel Macs; `uname -m` reports `arm64` or `x86_64`. This message means a single-architecture local build is running on the other processor: rebuild it with `packaging/macos/build_app.sh --arch universal` and check with `lipo -archs Formularly.app/Contents/MacOS/formularly-bin`.

### Linux: `AppImages require FUSE to run` or a sandbox error

AppImages need FUSE 2. Install the `libfuse2` package for your distribution, or start the AppImage with:

```bash
./Formularly-0.4.1.0-linux-x64.AppImage --appimage-extract-and-run
```

If a packaged build fails to start on a distribution that restricts unprivileged user namespaces, install the `.deb` package instead.

### Linux: `error while loading shared libraries` or `GLIBC_... not found`

The binary was built for a newer C library than the system provides. Use the `.deb` package or the AppImage built for your distribution, or build from source on that computer (`cargo build --release`).

### Self-test reports a failed check

Run the self-test from the installed application or the source checkout:

```bash
formularly selftest
```

Each check prints its expected and actual value. A failed document or solver check usually means the installation is incomplete: reinstall, or run `cargo build --release` again from the checkout. The built-in self-test does not need network access, Python or Node.

### The editor does not open its own window

`formularly` and `formularly serve --open --app-window` show the editor in Formularly's own native window through the `formularly-window` host: WebView2 on Windows, WKWebView on macOS and WebKitGTK 4.1 on Linux. When the web view runtime or the window host is missing, Formularly shows or prints a plain error naming what is missing and does not open a browser instead. On Linux install `libwebkit2gtk-4.1-0` (the `.deb` does this automatically; the AppImage checks for it at startup); on Windows install the Microsoft Edge WebView2 Runtime. `formularly serve --open` without `--app-window` intentionally runs the separate web version in the default browser; the address printed at startup (`http://127.0.0.1:8000/` by default) also opens in a browser.

### The interface does not change after updating

The service worker (`app/sw.js`) keeps the previous app shell until it is refreshed. Hard-refresh the page (Ctrl+F5, or Cmd+Shift+R on macOS), close and reopen the PWA, or clear the site data for `127.0.0.1:8000`. Starting the service on a different port also forces a fresh copy.

## Windows installation and opening

### Word or PowerPoint: `The server application, source file, or item cannot be found` when double-clicking an equation

The `Formularly.Equation` OLE class is not registered correctly for the registry view and account of the program asking for it, or the registered server program no longer exists. Run `powershell -ExecutionPolicy Bypass -File scripts\windows\check-ole.ps1` to see the keys in both registry views and the result of `CLSIDFromProgID`, `ProgIDFromCLSID`, `CoGetClassObject` and `CoCreateInstance` from 64-bit and 32-bit processes.

1. Re-run the installer, or from a checkout:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
   powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1
   ```

2. For Word and PowerPoint started from the Start menu, install the class machine-wide from an elevated PowerShell window and verify it with the same option. The machine-wide install writes the class under `HKLM\Software\Classes` and removes a legacy per-user `HKCU\Software\Classes` registration:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -MachineWide
   powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1 -MachineWide
   ```

3. `scripts\windows\verify.ps1` checks that the class keys use the COM layout expected on Windows: `CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}` has the subkeys `LocalServer32`, `ProgID`, `VersionIndependentProgID` and `InProcHandler32` with default values, `Formularly.Equation` has a `CLSID` value, and the registered server program is the quoted path of `formularly.exe` (COM starts it with `/Embedding`). Both the installer (machine-wide under `HKLM\Software\Classes` with its `WOW6432Node` view) and the script installer (per-user under `HKCU\Software\Classes` with its `WOW6432Node` view) write the class and ProgID in both registry views.
4. If the installation folder was moved or copied by hand, reinstall so the registered paths point at the new location. The uninstaller refuses to delete anything that is not one of the exact Formularly-owned registry keys, so removing an installation cannot touch other programs' classes. It also checks that the folder holds `formularly.exe` and `scripts\windows` before deleting it and refuses any other folder, source checkout, link or shared folder.

### Double-clicking an equation does nothing in a document Word opened in Protected View

Documents downloaded through a browser carry the Mark of the Web, so Word opens them in **Protected View**. While a document is in Protected View, Word blocks every embedded-object verb: `DoVerb` returns `E_FAIL` at once and no Formularly process starts. This is Word's own protection and applies to the equation objects of other editors as well; it is not an error in the object or its registration.

**Fix:** click **Enable Editing** in Word's yellow bar above the document (or **File → Info → Enable Editing**), then double-click the equation. To keep a downloaded file you trust out of Protected View, right-click it in File Explorer → **Properties** → check **Unblock**, or add its folder as a trusted location in Word's Trust Center. The web app's guide and export message show the same reminder.

To confirm what Word did, run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\check-word.ps1 -Document .\equation.docx
```

It reports whether the document opened in Protected View, reads `OLEFormat.ProgID` and `OLEFormat.ClassType` for each equation (through the Protected View window if needed), and prints the Enable Editing instruction.

### Word shows an empty `OLEFormat.ProgID` for a Formularly equation

PowerPoint reads `Formularly.Equation`, and the document and embedded object carry the ProgID in every place Office reads it: the `<o:OLEObject ProgID="Formularly.Equation">` anchor, the `\x01CompObj` stream and the `CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\ProgID` registry value. Word's `OLEFormat.ClassType` also returns `Formularly.Equation`, while `OLEFormat.ProgID` can still be empty on some Word builds.

Run the probe with an equation document of another editor in the same Word instance to decide whether the empty value is Word's own behaviour:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\check-word.ps1 -Document .\formularly.docx -ControlDocument .\other-equation.docx
```

- If the control document also returns an empty `OLEFormat.ProgID`, Word returns an empty value for embedded objects in that Word instance; the object and registration are not the cause.
- If the control document returns a ProgID and the Formularly object does not, re-check the machine-wide installation (previous entry), run `scripts\windows\check-ole.ps1` in both 64-bit and 32-bit PowerShell, and save the report together with the `check-word.ps1` JSON (`-Json`).
- The 0.3.0.3 check measured the empty ProgID while only the per-user registration was installed, on a Windows build where per-user out-of-process COM servers did not start. Re-measure with the machine-wide MSI in a Word started normally from the Start menu or File Explorer.

### Formularly's data folders remain after uninstalling

The uninstaller asks whether to keep them in an interactive console (`Keep Formularly local data ...? [Y/n]`: only an explicit "No" removes them; "Yes", Enter or closing the dialog keeps all three). In an unattended run (`-Silent`, `-Quiet`, or a console whose input is redirected) it removes them unless `-KeepData` is passed; `-RemoveData` (alias `-Purge`) also removes them without asking. The folders the MSI action manages are `%LOCALAPPDATA%\Formularly\ole`, `runtime` and `certificates`; other files in that folder are preserved and linked or junction folders are refused. The MSI runs a deferred, impersonated DLL custom action after `RemoveFiles` in the execution script: it deletes each folder with retries, verifies each is gone, removes the parent only when empty, writes every step to the Windows Installer log and shows a plain-word warning for any folder that truly remains. The MSI closes a running Formularly before it removes anything (the installer log shows each step as `Formularly close: ...`). If the folders come back after removal, a Formularly started again (or a test that used the real user folder) recreated them: close Formularly, remove the folders by hand if wanted, and note that a running instance creates `runtime` and `ole` again. Tests use temporary folders so they do not touch the real data folder.

### The installer's own verification fails after installation

Run the verifier directly to see which check failed:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1
```

For a machine-wide installation add `-MachineWide` to the installer, verifier and uninstaller. To check an executable in another folder without comparing it with the machine's own registration, pass `-SkipRegistry`; `-RegistrySnapshot <file>` compares the expected values against a JSON snapshot instead.

The usual causes are a restricted `PATH` in the current window (open a new terminal), a running instance still holding files (close Formularly), or an antivirus scanner locking a newly written file. Re-running the installer repairs the registry entries, shortcuts and manifests. `scripts\windows\install.ps1 -DryRun` validates the script installation plan without writing anything; `scripts\windows\build_installer.ps1 -DryRun` validates the complete MSI package (files, cabinet, registry values, shortcuts and sequence table).

### PowerShell: `... cannot be loaded because running scripts is disabled on this system`

The default execution policy blocks script files. Either call the script with `-ExecutionPolicy Bypass` for that run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
```

or use the double-click wrapper `scripts\windows\install.cmd`, which passes the option only for the script it starts.

### `Formularly` does not appear in the Start menu or on the desktop

The script installer was run with `-NoShortcuts`, `-NoStartMenuShortcut` or `-NoDesktopShortcut`, or the shortcuts were deleted. Re-run the installer (`scripts\windows\build_installer.ps1` for the MSI, or `scripts\windows\install.ps1` without those options for a script install). The Start menu and desktop shortcuts start `formularly.exe`; use Settings -> Apps -> Installed apps to uninstall the MSI, or `scripts\windows\uninstall.ps1` for a script install. If Windows SmartScreen warns about an unknown publisher, the MSI is unsigned because no code-signing certificate was configured.

### A double-clicked launcher starts and immediately closes

When Formularly is started by double-clicking and exits with an error, the message can disappear with the window. Open a terminal window and run `formularly serve --port 8000` (or `formularly selftest`) to see the output directly.

## Word and PowerPoint add-ins

### The add-in pane is blank, shows a certificate error, or reports that the add-in could not be loaded

The pane loads from `https://localhost:8443`, so three things must all be true:

1. The HTTPS service is running: `formularly serve --https --port 8443 --mcp-port 8765`.
2. The certificate is trusted for the current user (see [INSTALL.md](INSTALL.md)).
3. The address matches the manifest: `https://localhost:8443`. Opening `https://localhost:8443/office/word-addin/taskpane.html` (or `office/powerpoint-addin/taskpane.html`) directly in a browser is the quickest way to see whether the certificate and the service are healthy.

The helper `node scripts/office/office_cert.mjs ensure` followed by `node scripts/office/office_cert.mjs trust` creates the pair and trusts it for the current user on Windows, macOS and Linux; `node scripts/office/office_doctor.mjs --https` then checks the manifests, panes, HTTPS serving and protocol registration in one run. The installed application offers the same operations as `formularly office cert ensure`, `formularly office cert trust` and `formularly office doctor --https`.

If the browser shows `NET::ERR_CERT_AUTHORITY_INVALID`, the certificate is not trusted in that browser. The certificate is `localhost-cert.pem` in the per-user certificate folder (Windows `%LOCALAPPDATA%\Formularly\certificates`, macOS `~/Library/Application Support/Formularly/certificates`, Linux `~/.local/share/formularly/certificates`). Chrome, Edge and Chromium on Linux use the NSS database (`~/.pki/nssdb`); Firefox has its own store and needs the certificate imported under Settings → Privacy & Security → Certificates. On Windows and macOS, trusting the certificate for the current user (commands in [INSTALL.md](INSTALL.md)) covers the installed browsers.

### Windows rejects the local certificate as invalid

A certificate is rejected when the key pair does not match, when an extension is duplicated, when the certificate profile does not match the development leaf profile, or when the validity period has passed or the system clock is far off. OpenSSL 3 in particular rejects a certificate that carries two copies of `basicConstraints`, `subjectKeyIdentifier` or `authorityKeyIdentifier`, which happens when a global `openssl.cnf` adds its own extension block; OpenSSL 1.1.1 also requires a `[req]` `distinguished_name` entry in the configuration file. The certificate helpers avoid both problems by writing a private configuration with `[req]` (`distinguished_name`, `prompt = no`) and an extensions block and passing it with `-config` and `-extensions`; they also parse the result, check the profile and load it through a TLS context before writing the files.

Regenerate the pair and trust it again:

```bash
node scripts/office/office_cert.mjs ensure --force
node scripts/office/office_cert.mjs trust
node scripts/office/office_cert.mjs verify
```

Add `--backend openssl` to `office_cert.mjs` to use the OpenSSL generator (the default uses Node's built-in generator); `office_cert.py` uses OpenSSL when it is available and falls back to its built-in generator. Add `--dir DIR` to write to another folder. The installed application exposes the same operations as `formularly office cert ensure --force` and `formularly office cert trust`. The certificate is a self-signed CA:FALSE leaf (`basicConstraints` critical CA:FALSE, `keyUsage` critical `digitalSignature` and `keyEncipherment`, `extendedKeyUsage` `serverAuth`) with `localhost`, `127.0.0.1` and `::1` as subject alternative names. After regenerating, close and reopen the browser and the Office application; Office caches the pane's certificate state until the pane is reloaded.

### The add-in does not appear after uploading the manifest

- Confirm you uploaded the manifest for the right host: `office/word-addin/manifest.xml` for Word, `office/powerpoint-addin/manifest.xml` for PowerPoint.
- On Windows, `powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install` registers both manifests under the per-user developer key; `formularly office sideload install` does the same. Restart Word or PowerPoint afterwards.
- On macOS the manifest must sit inside the container's `wef` folder (see [INSTALL.md](INSTALL.md)); restart the application after copying it. `sh scripts/office/sideload.sh install` copies both manifests there.
- On the web, the manifest is stored in the browser's local storage. Clearing site data or switching browsers means uploading it again.
- Clear the Office cache and restart Office. On Windows delete the contents of `%LOCALAPPDATA%\Microsoft\Office\16.0\Wef\`. On macOS delete the contents of `~/Library/Containers/com.microsoft.Word/Data/Documents/wef` (or `com.microsoft.Powerpoint`) and `~/Library/Containers/com.Microsoft.OsfWebHost/Data/`.
- In the add-in pane, Ctrl+F5 reloads the pane's HTML and JavaScript without clearing the cache.

### The ribbon tab shows the buttons but nothing happens

The pane frames are blocked or the service stopped. Check `/api/health` on the HTTPS address in the same browser, then close and reopen the pane. Office caches the previous pane source until Ctrl+F5 or the cache clear described above.

### Word or PowerPoint shows a "cannot insert" or "read-only" message when editing

Formularly equations are edited in Formularly, not inside Word's or PowerPoint's own equation editor. Double-click the equation (or choose **Edit Equation** in the add-in pane) to open it for editing; saving updates the stored data and the drawing in the document. For documents that still contain Word equations from an older version, open them with Formularly so they are converted to Formularly equations (`formularly convert to-own file.docx` does the same from the command line); **Convert to Word equation** remains available for a single equation as `formularly convert to-word file.docx` but never runs by default.

### Word or PowerPoint for the web cannot reach the service

Word/PowerPoint for the web runs in the browser on the user's computer and loads the pane from `https://localhost:8443` on that same computer. Start the service on that computer, trust the certificate in that browser, and keep the port at 8443. A service on another machine is not reachable through `localhost`; host Formularly at an HTTPS address both sides can reach and update the URLs in both manifests under `office/word-addin/` and `office/powerpoint-addin/`.

## Command line and API

### Command-line output is empty or PowerShell does not wait

`formularly.exe` is a Windows GUI-subsystem program (so Word, PowerPoint and the Start menu never show a console window). Its standard-handle setup preserves redirected files and pipes and attaches to a parent console when needed, opening `CONIN$`/`CONOUT$`. `cmd /c formularly.exe --version` and batch files wait and print; an interactive `cmd` does not wait for a GUI program unless you use `start /wait`, and PowerShell launches GUI-subsystem programs asynchronously and does not read a redirected output pipe when the program is the only command. Use `formularly` when `formularly.com` (the console-subsystem launcher built as `formularly-console.exe`) is beside the executable — cmd and PowerShell resolve `.com` before `.exe` — or call `formularly.com`, `formularly.cmd`, pipe the program (`formularly.exe doctor | Out-String`), or use `Start-Process -Wait -NoNewWindow -RedirectStandardOutput output.txt -RedirectStandardError error.txt`. Scripts using `System.Diagnostics.Process` with redirected streams can call `formularly.exe` directly.

### Installing a newer, same or older MSI version

The MSI upgrades an older installation through its `Upgrade` table, `FindRelatedProducts` and `RemoveExistingProducts`; files and registration are replaced and `%LOCALAPPDATA%\Formularly` data is kept. Installing the same version, or an older package over a newer installed version, stops with a plain message before any files are changed; uninstall the existing version first when you really want to change to an older package.

### `Provide --latex or --ast-file` from `formularly export`

The export command needs the equation to export. Pass `--latex '...'`, `--input <file>` or `--ast-file path/to/equation.json` together with `--format docx|pptx|odt|svg|png|latex` and `--out <file>`:

```bash
formularly export --format docx --latex 'x^2 - 1' --out equation.docx
formularly export --format pptx --ast-file equation.json --out equation.pptx
formularly export --format png --input equation.tex --out equation.png
```

### `Invalid JSON body: ...` or `Request body too large` from the API

The request body is not valid JSON or exceeds 30 MB. Check the `Content-Type: application/json` header and the payload; large images should go through the multipart OCR endpoint instead of a base64 JSON field.

### `Missing 'name'` or `No image supplied` from `/api/tools/call` or `/api/ocr`

`/api/tools/call` requires `{"name": "<name>", "arguments": {...}}`. `/api/ocr` expects `image_base64` (or an `image` data URL / multipart `image` field). Include both fields before retrying.

### `External OCR provider failed: ...`

The optional `OCR_PROVIDER_URL` endpoint was unreachable or returned an error. Unset `OCR_PROVIDER_URL` to use the built-in offline recognizer, or check the external provider's URL and credentials.

### The MCP endpoint does not answer

- Over stdio, start `formularly mcp --stdio` and send newline-delimited JSON-RPC or `Content-Length` framed messages.
- Over HTTP, start `formularly serve --mcp-port 8765` or `formularly mcp --http --port 8765` and post to `/mcp`.
- A single call from a terminal: `formularly mcp --call solve_equation '{"equation": "x^2 - 5x + 6 = 0"}'`.

### `formularly selftest` reports a failed check

Run the self-test from the installed application or the source checkout. A failing check prints the expected and actual value next to the cross mark; reinstall or rebuild if a document or solver check fails. The Rust suite is `cargo test --workspace` and the JavaScript suite is `node --test tests/js/*.test.mjs`; both are development suites and are not needed to use the application.

## Frequently asked questions

### Where are my settings, cache and certificate?

Under the per-user folders listed in [STORAGE.md](STORAGE.md): `%APPDATA%\Formularly` and `%LOCALAPPDATA%\Formularly` on Windows, `~/Library/Application Support/Formularly` and `~/Library/Caches/Formularly` on macOS, and `~/.config/formularly`, `~/.local/share/formularly` and `~/.cache/formularly` on Linux. Nothing is written into the program folder. Set `FORMULARLY_HOME` to move all of them under one directory.

### How do I reset Formularly to a clean state?

Stop the service, then delete the cache and data folders above (keep the certificate folder if you do not want to trust the certificate again). Browser-side history and settings live in the browser's site data for `127.0.0.1:8000`; clearing site data resets those as well and removes sideloaded Office manifests from Word/PowerPoint for the web.

### Can I run Formularly without administrator rights?

Yes. The installers, the application, the certificate, the shortcuts and the registry entries all live in your user profile. Only the optional Linux `--system` prefix and the `.deb` package use system folders, and both ask for `sudo`.

### Can I use Formularly without an internet connection?

Yes. The editor, calculator, chemistry workspace, document commands and MCP tools run locally, and the installers are self-contained: nothing is downloaded at install time or on first start. The PWA and the native window work offline after the first load. See [OFFLINE-INSTALL.md](OFFLINE-INSTALL.md).

### Which port should I use for the Office add-ins?

Keep the HTTPS service on port 8443, because both manifests point at `https://localhost:8443`. If another program owns 8443, stop it or update the manifest URLs to a free HTTPS port and re-upload them to Office.

### The interface is stuck on an older version after an update

Hard-refresh the page, close and reopen the PWA, or clear the site data for the local address. The service worker cache name includes the application version, so a new version replaces the old cache on the next load.

### I upgraded from 0.3.0.0 and still have a `.venv` folder

Version 0.4.1.0 is a native application and does not use the Python virtual environment or Python packages from 0.3.0.0. Delete the `.venv` folder after installing 0.4.1.0; your settings, equation library and certificates in the per-user folders are kept.

### How do I check that a download was not damaged?

Every release publishes `SHA256SUMS`. Compare the file hash on Windows with `Get-FileHash -Algorithm SHA256 <file>` (or `certutil -hashfile <file> SHA256`), and on macOS or Linux with `shasum -a 256 <file>` or `sha256sum <file>`. The signature and manifest details are in [SIGNING.md](SIGNING.md).
