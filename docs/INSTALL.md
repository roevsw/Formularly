# Installing Formularly

Formularly 0.4.1.0 runs entirely on your own computer. The application is a native program written in Rust with the JavaScript maths engine embedded, and a small local service serves the editor, the calculator and the API on `127.0.0.1`. You use it in a browser, in Formularly's own native window, or inside Word and PowerPoint through the add-ins. Equations, settings and history stay local.

No Python installation is needed, and there are no runtime packages to install first: each download is self-contained. This guide covers Windows, macOS (Apple Silicon and Intel) and Linux, the desktop application, and the Word and PowerPoint add-ins on desktop and on the web. Every scripted shortcut is also written out as a manual command, so nothing here depends on running an installer.

## Contents

- [What you need](#what-you-need)
- [Install and start](#install-and-start)
- [Start options](#start-options)
- [Desktop application and native window](#desktop-application-and-native-window)
- [Word and PowerPoint add-ins](#word-and-powerpoint-add-ins)
- [Opening .eqe files and formularly:// links](#opening-eqe-files-and-formularly-links)
- [Per-system notes](#per-system-notes)
- [Where Formularly stores files](#where-formularly-stores-files)
- [Building from source](#building-from-source)
- [Platform installers and packages](#platform-installers-and-packages)
- [Upgrading](#upgrading)
- [Uninstalling](#uninstalling)
- [Scripts and repository helpers](#scripts-and-repository-helpers)
- [Getting help](#getting-help)

## At a glance

| I want to… | Windows | macOS (Apple Silicon and Intel) | Linux |
|---|---|---|---|
| Install for everyone | run `Formularly-<version>-win-x64.msi` | open `Formularly-0.4.1.0-mac-universal.dmg` and copy `Formularly.app` to Applications | `sudo apt install ./Formularly-0.4.1.0-linux-x64.deb`, or run the `.AppImage` |
| Start Formularly | Start menu **Formularly** or `formularly` | open `Formularly.app` | `formularly` or the applications menu |
| Run the service by hand | `formularly serve --port 8000 --open` | `formularly serve --port 8000 --open` | `formularly serve --port 8000 --open` |
| Use the Word/PowerPoint add-ins | HTTPS on 8443, trust the certificate, upload the manifest | same; Word/PowerPoint for Mac or the web | Word/PowerPoint for the web in the browser |
| Build from source | `cargo build --release` | `cargo build --release` | `cargo build --release` |

## What you need

| System | To run Formularly | To build from source | Notes |
|---|---|---|---|
| Windows 10/11 (x64 or ARM64) | Nothing else; the installer is self-contained | Rust stable toolchain and the MSVC C++ build tools (Visual Studio 2022 Build Tools with the Windows 10/11 SDK 10.0.26100 or newer); Node 20+ only for the JavaScript tests and the engine bundle | The embedded JavaScript runtime ships ready-made bindings for x86_64 Windows, so libclang is not needed on x64. Building the ARM64 native target from an ARM64 Windows host works the same way; a cross-compile from x64 needs a C compiler for ARM64 and, for architecture/OS combinations without ready-made bindings, libclang (bindgen). The standard MSI installs for all users and asks for administrator rights once; the script installer defaults to a per-user install that needs no administrator rights. |
| macOS (Apple Silicon and Intel) | Nothing else; the universal application bundle is self-contained | Rust stable toolchain and Xcode Command Line Tools; Node 20+ only for the JavaScript tests and the engine bundle | Ready-made bindings exist for x86_64 and aarch64 macOS, so libclang is not needed. One universal bundle runs on both architectures. |
| Linux (x86_64 and aarch64, glibc) | `libwebkit2gtk-4.1-0` (installed by the `.deb`; the AppImage needs it on the host), GTK 3 (`libgtk-3-0` or `libgtk-3-0t64`) | Rust stable toolchain, a C compiler (`build-essential`), `pkg-config` and the WebKitGTK development packages (`libgtk-3-dev`, `libwebkit2gtk-4.1-dev`, `libsoup-3.0-dev`, `libjavascriptcoregtk-4.1-dev`); Node 20+ only for the JavaScript tests and the engine bundle | Ready-made bindings exist for x86_64 and aarch64 Linux, so libclang is not needed. On other architectures (for example 32-bit x86 or musl) the runtime generates its bindings with bindgen, which needs libclang headers (`libclang-dev`); set `BINDGEN_EXTRA_CLANG_ARGS` when they live in a non-default place. `certutil` from `libnss3-tools` is needed to trust the add-in certificate in Chromium-based browsers. AppImages need FUSE 2 or `--appimage-extract-and-run`. |
| Word / PowerPoint | Microsoft 365 desktop on Windows or macOS, or Word/PowerPoint for the web in a current browser | — | Nothing else is needed to use the add-ins. |

Check the version of an installed copy:

```bash
formularly --version   # prints the product version 0.4.1.0
```

The build tools are only needed when compiling from source:

```bash
cargo --version        # Rust toolchain
node --version         # JavaScript tests and the embedded engine bundle
```

To confirm the processor architecture on macOS or Linux:

```bash
uname -m
```

`arm64` or `aarch64` means Apple Silicon or ARM64; `x86_64` means Intel or AMD64. Every download is built for one architecture; pick the matching file.

## Install and start

### Windows

1. Download `Formularly-<version>-win-x64.msi` (or `Formularly-<version>-win-arm64.msi` on Windows 11 on ARM), or build it from a checkout with `scripts\windows\build_installer.ps1`.
2. Run the installer. It installs for every account under `%ProgramFiles%\Formularly`, writes the OLE class under `HKLM\Software\Classes` in both registry views, and asks for administrator rights once through the standard Windows Installer elevation dialog. When Windows SmartScreen shows a warning for a new publisher, choose **More info → Run anyway**. The MSI is unsigned unless a code-signing certificate is supplied to the build script; see [Platform installers and packages](#platform-installers-and-packages).
3. Start Formularly from the Start menu or the desktop shortcut; both start `formularly.exe`, the same program as the `formularly` command. The installer does not add the install folder to `PATH`, so in a terminal run `%ProgramFiles%\Formularly\formularly.exe` (or `%ProgramFiles%\Formularly\formularly.com` for synchronous console output; add the folder to `PATH` yourself to type `formularly`).
4. Portable copy: extract the portable archive and run `formularly.exe`.

The MSI installs `formularly.exe`, `formularly-window.exe` (the native window host), `formularly-desktop.exe` and `formularly.com` (the console-subsystem launcher built as `formularly-console.exe` in `formularly-cli`) when present, `app/`, `data/`, `office/`, `examples/`, the scripts under `scripts\windows\` (including `check-ole.ps1`, `check-scripts.ps1` and `check-word.ps1`), the icon and the documents into `%ProgramFiles%\Formularly`. Every registry value that names the executable uses Windows Installer's formatted `[INSTALLDIR]` token and the shortcuts use the `INSTALLDIR` directory key, so the registration follows the folder actually chosen (including another drive or `msiexec /i Formularly.msi INSTALLDIR=D:\Formularly`). It creates the Start menu and desktop shortcuts, registers the `.eqe` file type, the `formularly://` protocol and the `Formularly.Equation` OLE class under `HKLM\Software\Classes` and its `WOW6432Node` view, adds Formularly to Installed apps, and carries an `Upgrade` table with `FindRelatedProducts`/`RemoveExistingProducts` so a newer package replaces an older installation while keeping local data. Installing the same version, or an older package over a newer installation, stops with a plain message. `scripts\windows\check-ole.ps1`, installed in `<install>\scripts\windows\`, reports the registration in both registry views and probes `CoGetClassObject` and `CoCreateInstance` from 64-bit and 32-bit processes. The installed `formularly.exe` accepts the same options as the built binary:

```powershell
formularly                       # start Formularly and open the editor
formularly --version             # print the version and exit
formularly serve --port 8010     # run the local service on another port
formularly "C:\Users\you\equation.eqe"
formularly "formularly://edit?file=C%3A%5CUsers%5Cyou%5Cequation.eqe"
```

From a source checkout the PowerShell scripts install the same payload without building an MSI: `scripts\windows\install.ps1` defaults to `%LOCALAPPDATA%\Programs\Formularly` and `scripts\windows\install.cmd` is its double-click wrapper:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -MachineWide
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -DryRun
```

`-DryRun` prints the planned changes without writing files or registry values, `-InstallDir <folder>` chooses another destination, `-MachineWide` installs for every account under `%ProgramFiles%\Formularly` with the class and ProgID in `HKLM\Software\Classes` and needs an elevated PowerShell window, and `-NoShortcuts`, `-NoAssociations`, `-NoProtocol`, `-NoUninstallEntry`, `-NoLaunch`, `-SkipVerify` and `-SkipSelftest` leave individual pieces out. The script installer writes and removes registry values through the .NET registry API with exact `REG_SZ` and `REG_DWORD` kinds. `scripts\windows\verify.ps1` checks an installation (`-MachineWide` for a machine-wide one) and prints JSON results; `-SkipRegistry` leaves the registry unread and `-RegistrySnapshot <file>` compares the expected values against a JSON snapshot instead of the live registry. `scripts\windows\uninstall.ps1` removes only the Formularly-owned files and registry keys that the installer created, refuses shared registry parents such as `HKCU\Software\Classes`, deletes the installation folder only when it holds `formularly.exe` and `scripts\windows`, and removes or keeps the local data folders according to `-RemoveData` (alias `-Purge`), `-KeepData`, `-Silent` or an interactive question. The machine-wide script install also detects and removes a legacy per-user `HKCU\Software\Classes` registration; `-CleanLegacyUser` removes the old per-user program folder too. `scripts\windows\check-scripts.ps1` checks every PowerShell script for Windows PowerShell 5.1 compatibility, and `formularly doctor` checks an installation read-only (files, registration in both views, shortcuts, data folders; `--snapshot`, `--plan`, `--check-ole`, `--json`).

### macOS (Apple Silicon and Intel)

1. Download `Formularly-0.4.1.0-mac-universal.dmg` (or the `.zip` archive). The bundle is universal: the same `Formularly.app` runs on Apple Silicon and Intel Macs.
2. Open the disk image and copy `Formularly.app` into Applications, or from a terminal:

   ```bash
   ditto Formularly.app /Applications/Formularly.app
   ```

3. Open `Formularly.app`. For an unsigned or downloaded local build, right-click it and choose **Open** the first time, or clear the quarantine flag:

   ```bash
   xattr -dr com.apple.quarantine /Applications/Formularly.app
   ```

4. Register the bundle with LaunchServices after copying or moving it (optional; launching the app once does the same for most systems):

   ```bash
   packaging/macos/register.sh --app /Applications/Formularly.app
   ```

5. The command-line entry point is inside the bundle at `/Applications/Formularly.app/Contents/MacOS/Formularly` (it starts the bundled native executable `formularly-bin` with the bundle's resources). To run it from a terminal by name, add a link on your `PATH`:

   ```bash
   ln -s /Applications/Formularly.app/Contents/MacOS/Formularly /usr/local/bin/formularly
   ```

   If `/usr/local/bin` is not writable for your user, create `~/.local/bin/formularly` instead and add `~/.local/bin` to your `PATH`. In a source checkout, `packaging/macos/Formularly.command` starts the same application in a Terminal window.

The application bundle declares `.eqe` and `.fqeq` documents and the `formularly://` URL scheme, so Finder and links in other applications open documents and links directly. The bundle carries the application and document icons (`Formularly.app/Contents/Resources/formularly.icns` and `formularly-eqe.icns`, generated from `packaging/macos/formularly.icns` and `packaging/macos/formularly-eqe.icns`).

### Linux

1. Debian and Ubuntu: install the package, or run the AppImage:

   ```bash
   sudo apt install ./Formularly-0.4.1.0-linux-x64.deb
   chmod +x Formularly-0.4.1.0-linux-x64.AppImage
   ./Formularly-0.4.1.0-linux-x64.AppImage
   ```

   On a distribution without FUSE 2, start the AppImage with `./Formularly-0.4.1.0-linux-x64.AppImage --appimage-extract-and-run`.

2. From a source checkout, `packaging/linux/install.sh` installs for the current user into `~/.local` by default:

   ```bash
   ./packaging/linux/install.sh --help
   ./packaging/linux/install.sh
   ./packaging/linux/install.sh --prefix ~/.local --quiet
   sudo ./packaging/linux/install.sh --system
   ```

   It copies the application and the `formularly-window` window host to `PREFIX/lib/formularly` and installs the `formularly` command in `PREFIX/bin`. Desktop integration goes to `$XDG_DATA_HOME` (usually `~/.local/share`): the desktop entry, the `.eqe` MIME type (`application/x-formularly-eqe`), the `x-scheme-handler/formularly` scheme, the hicolor icons, AppStream metadata and the manual page. The `.eqe` type and the `formularly://` scheme are made the defaults with `xdg-mime`. `--destdir DIR` stages files without touching desktop databases and `--no-register` leaves them untouched. `packaging/linux/uninstall.sh` reverses the installation for the same prefix; add `--purge` to remove the per-user configuration, cache and state folders as well, and `--keep-associations` to leave the `.eqe` and `formularly://` defaults in `mimeapps.list`.

3. Build a `.deb` or an AppImage from a checkout with `packaging/linux/build_deb.sh` (requires `dpkg-deb`) and `packaging/linux/build_appimage.sh`. Both write to `dist/linux/` by default: `formularly_<version>_<arch>.deb` and `Formularly-<version>-<arch>.AppImage`. Pass `--version`, `--arch`, `--binary`, `--window-binary` and `--output-dir` to override the defaults.

## Start options

With no command, `formularly` starts the local service and opens the editor:
`formularly` and `formularly serve` are the same server. `formularly serve` accepts:

| Option | Default | Purpose |
|---|---|---|
| `--host` | `127.0.0.1` | Address to listen on. Keep the loopback address unless you deliberately want to reach the editor from another device. |
| `--port` | `8000` | HTTP port; `0` picks any free port. |
| `--https` | off | Serve HTTPS with the local certificate, which the Office add-ins need. |
| `--open` / `--no-browser` | off | Open the editor after start, or start without opening anything. Without `--app-window` this starts the separate web version in the default browser. |
| `--app-window` | off | With `--open`: show the editor in Formularly's own native window instead of the browser. Starting Formularly without a command selects this. |
| `--mcp-port` | off | Also expose the MCP HTTP endpoint on this port. |
| `--quiet` | off | Suppress request logging. |

Examples:

```bash
# Start with the defaults (http://127.0.0.1:8000) in Formularly's own window
formularly

# Plain HTTP on another port when 8000 is already taken
formularly serve --port 8010 --open

# HTTPS and MCP HTTP for the Word and PowerPoint add-ins
formularly serve --https --port 8443 --mcp-port 8765

# Start the service without opening a window, on a free port
formularly serve --no-browser --port 0
```

Stop the service with Ctrl+C.

Confirm an installation quickly:

- `http://127.0.0.1:8000/api/health` returns JSON containing `"ok": true` and the version.
- `formularly selftest` runs the built-in checks and prints one line per check plus a summary; the exit status is 0 when every check passes.
- `formularly --version` prints the product version `0.4.1.0`.
- `scripts/windows/verify.ps1` on Windows checks the installed executable (version and self-test) and the registry values and prints a JSON summary; add `-MachineWide` to check a machine-wide installation, `-SkipRegistry` to leave the registry unread, or `-RegistrySnapshot <file>` to compare against a JSON snapshot instead of the live registry.

### MCP over stdio and HTTP

```bash
formularly mcp --stdio
formularly mcp --http --port 8765
formularly mcp --list-tools
formularly mcp --call solve_equation '{"equation": "x^2 - 5x + 6 = 0"}'
```

The document commands work on `.docx`, `.pptx`, `.odt` and `.eqe` files without starting the service:

```bash
formularly export --format docx --title "Quadratic formula" --latex 'x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}' --out quadratic.docx
formularly export --format png --latex '\int_0^1 x^2\,dx = \frac{1}{3}' --out integral.png
formularly validate document.docx
formularly inspect document.docx
formularly format document.docx --size 24 --out formatted.docx
formularly renumber document.docx --template '({n})'
formularly reconcile document.docx
formularly convert to-own legacy.docx
formularly convert to-word document.docx
```

`validate` and `inspect` print JSON with an `ok` field, the equations found and any structural problems. `export` writes Formularly's own equations by default; `--word-equations` writes Word equations (OMML) instead. `convert to-own` turns legacy Word equations and `Equation.DSMT4` objects of other editors into Formularly's own equations, while `convert to-word` is the explicit **Convert to Word equation** command for one equation.

`formularly examples --out <dir>` writes the sample documents, and `formularly install --user` prints or performs the per-user installation for the current system.

## Desktop application and native window

Formularly is a native application: the Rust binary (`formularly`, `formularly.exe` on Windows) contains the local service, the embedded JavaScript maths engine, the picture and document writers and the Windows OLE server. Starting it opens the editor in Formularly's own application window, hosted by the operating system web view (WebView2 on Windows, WKWebView on macOS, WebKitGTK 4.1 on Linux) inside the `formularly-window` program installed beside `formularly`:

- `formularly` (or `formularly serve --open --app-window`) starts the service and opens the editor in Formularly's own native window through the `formularly-window` host. `formularly-desktop.exe` is the desktop shell that starts the service, opens the native window and can detach a tool into a native focus window of its own (`formularly-desktop --focus calculator`, or the detach button in the editor). `--browser` opens the web version in the default browser. When the system web view or the window program is unavailable, Formularly shows an explicit error and does not open a browser instead.
- `formularly serve --open` without `--app-window` runs the separate web version in the default browser.
- `formularly serve --no-browser` starts the service without opening a window.
- `formularly open <file-or-link>` hands an `.eqe` file or a `formularly://` link to the running instance, starting one when necessary, and opens it in Formularly's own window (the open window in panel mode, another window in window mode). Double-clicking an `.eqe` file or opening a `formularly://` link does the same through the operating system.

An instance that is already running is reused: a second launch hands its request to the running window instead of starting another server. The single-instance lock file lives in the per-user data folder (see [STORAGE.md](STORAGE.md)). You can also install the web app as a PWA: open `http://127.0.0.1:8000/` in Chrome or Edge and choose **Install app** from the address bar or the browser menu. The service worker (`app/sw.js`) caches the app shell under a versioned cache name, so the editor, calculator and chemistry workspace keep working offline after the first load; the local service is needed for documents, exports and the MCP tools.

## Word and PowerPoint add-ins

The add-ins are Office.js panes served by the local service. They work in Word and PowerPoint on Windows, Word and PowerPoint on macOS (Apple Silicon and Intel), and Word and PowerPoint for the web. The manifests point at `https://localhost:8443`, so the service must run on the same computer as the Office application or browser.

### Start the HTTPS service

```bash
formularly serve --https --port 8443 --mcp-port 8765
```

On first start the service generates a self-signed certificate for `localhost` and `127.0.0.1` named `localhost-cert.pem` together with its private key `localhost-key.pem`, in Formularly's per-user certificate folder:

| System | Certificate folder |
|---|---|
| Windows | `%LOCALAPPDATA%\Formularly\certificates` |
| macOS | `~/Library/Application Support/Formularly/certificates` |
| Linux | `~/.local/share/formularly/certificates` |

The pair is generated inside the application itself, so no external `openssl` program is needed on any system. The certificate is a CA:FALSE leaf (`basicConstraints` critical CA:FALSE, `keyUsage` critical `digitalSignature` and `keyEncipherment`, `extendedKeyUsage` `serverAuth`) with subject alternative names `localhost`, `127.0.0.1` and `::1`. The files are reused on later starts. A non-quiet start prints the certificate path. To use your own locally trusted certificate instead, set `FORMULARLY_TLS_CERT` and `FORMULARLY_TLS_KEY` to the two PEM files, or replace the generated pair before starting the service.

### Trust the local certificate

Office and browsers refuse to load the add-in panes until the certificate is trusted. On a development machine the Node helper under `scripts/office/` creates the pair and performs the trust operation; the manual commands below do the same work on any installation:

```bash
node scripts/office/office_cert.mjs ensure
node scripts/office/office_cert.mjs trust
node scripts/office/office_cert.mjs status
```

`office_cert.mjs` uses Node's built-in cryptography (Node 20 or newer) and needs neither an `openssl` program nor Python. Pass `--dir DIR` to choose the certificate folder (for example the per-user certificate folder listed above), `--backend openssl|builtin` to select the generator, and `--force` to replace an existing pair; `status` and `verify` print the paths and check the pair with a real TLS handshake. The installed application exposes the same operations as `formularly office cert ensure`, `trust`, `status` and `untrust`.

**Windows (current user, no administrator needed):**

```powershell
certutil.exe -user -addstore Root "$env:LOCALAPPDATA\Formularly\certificates\localhost-cert.pem"
```

Remove it later with:

```powershell
certutil.exe -user -delstore Root localhost
```

**macOS:**

```bash
security add-trusted-cert -d -r trustRoot -k ~/Library/Keychains/login.keychain-db "$HOME/Library/Application Support/Formularly/certificates/localhost-cert.pem"
```

macOS asks for your login password (or Touch ID) when the certificate is added to the keychain. Remove it later with:

```bash
security delete-certificate -c localhost ~/Library/Keychains/login.keychain-db
```

**Linux (NSS database for Chromium/Chrome/Edge, and the Debian/Ubuntu system store):**

```bash
mkdir -p "$HOME/.pki/nssdb"
certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n "Formularly localhost" -i "$HOME/.local/share/formularly/certificates/localhost-cert.pem"
sudo cp "$HOME/.local/share/formularly/certificates/localhost-cert.pem" /usr/local/share/ca-certificates/formularly-localhost.crt
sudo update-ca-certificates
```

The `certutil` command comes from the `libnss3-tools` package on Debian/Ubuntu (`nss-tools` on Fedora). Firefox keeps its own certificate store: import `localhost-cert.pem` from the certificate folder under Settings → Privacy & Security → Certificates → View Certificates → Authorities → Import, or set `security.enterprise_roots.enabled` to `true` in `about:config`.

To undo the trust, run `node scripts/office/office_cert.mjs untrust` (or `formularly office cert untrust`), or use the removal command for the system above.

### Sideload the manifest

**Word or PowerPoint on Windows**

1. Open a document or presentation.
2. Choose **Home → Add-ins → More Add-ins** (in some builds **Insert → Get Add-ins** or **File → Get Add-ins**).
3. Open **My Add-ins** and choose **Upload My Add-in** (in some builds **Manage My Add-ins → Upload**).
4. Select `office\word-addin\manifest.xml` for Word or `office\powerpoint-addin\manifest.xml` for PowerPoint and confirm.

The helper `scripts\office\sideload.ps1 install` registers both manifests under `HKCU\Software\Microsoft\Office\16.0\WEF\Developer`, which is the per-user developer sideload key; `-TrustCert` also trusts the certificate in the same run, and `uninstall` removes the values again:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install
```

**Word or PowerPoint on macOS**

1. Copy the manifest into the app's sideload folder, creating the folder if it does not exist:
   - Word: `/Users/<you>/Library/Containers/com.microsoft.Word/Data/Documents/wef`
   - PowerPoint: `/Users/<you>/Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef`
2. Restart Word or PowerPoint and open a document.
3. Choose **Home → Add-ins** and select **Formularly for Word** or **Formularly for PowerPoint**.

`sh scripts/office/sideload.sh install` copies both manifests into the two `wef` folders; `status` reports whether they are installed and `uninstall` removes them.

**Word or PowerPoint for the web**

1. Open a document at `https://office.com/` in a browser on the same computer as the service.
2. Choose **Home → Add-ins → More Settings**.
3. On the **Office Add-ins** dialog choose **Upload My Add-in**, browse to the manifest (`office/word-addin/manifest.xml` or `office/powerpoint-addin/manifest.xml`) and upload it.
4. The sideloaded manifest lives in the browser's local storage. Clearing site data or the browser cache, or switching browsers, means uploading it again. On Linux, `sh scripts/office/sideload.sh install` stages both manifests in a folder ready for this upload dialog.

### Add-in helpers

The certificate and readiness helpers under `scripts/office/` (Node 20 or newer) and the installed `formularly office` commands work on any system without Office installed:

| Command | Purpose |
|---|---|
| `node scripts/office/office_cert.mjs ensure` | Create the local certificate pair (`--force` replaces an existing pair, `--dir DIR` chooses the folder, `--backend openssl\|builtin` selects the generator). |
| `node scripts/office/office_cert.mjs trust` | Trust the certificate for the current user (Windows `certutil`, macOS login keychain, Linux NSS database); `untrust` removes it, `status` shows certificate details and the trust state, `verify` checks the key pair and a real TLS handshake, and `export` prints the file to import by hand; `trust --system` updates the system store on Linux. |
| `node scripts/office/office_doctor.mjs` | Check both manifests (identifiers, version, hosts, URL origins, icons), the pane files, HTTPS serving, the export endpoints, the certificate and protocol registration. Add `--https` to start the HTTPS service for the checks, `--json` for a machine-readable summary, `--strict` to treat warnings as failures, `--live URL` to probe a running service, `--skip-server` or `--skip-protocol` to leave out those parts, and `--expect-version V`, `--port N` or `--base-url URL` to match another setup. |
| `formularly office cert ensure\|trust\|untrust\|status`, `formularly office doctor`, `formularly office sideload install\|status\|uninstall` | The same operations through the native command in the installed application (`--trust-cert` trusts the certificate in the same run). |
| `powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install` | Windows: register both manifests under `HKCU\Software\Microsoft\Office\16.0\WEF\Developer`; `-TrustCert` also trusts the certificate, and `status` and `uninstall` are available. |
| `sh scripts/office/sideload.sh install` | macOS: copy both manifests into the Word/PowerPoint `wef` folders; on Linux it stages them for the web upload. `status` and `uninstall` are available. |
| `powershell -ExecutionPolicy Bypass -File scripts\office\catalog.ps1 add` | Windows: register a shared-folder catalog under `HKCU\Software\Microsoft\Office\16.0\WEF\TrustedCatalogs` for a network share of manifests (`-Url <share>` and `-CopyManifests` copy both manifests there; `status` and `remove` are also available). |

The manual commands above do the same work and remain the fallback when a helper is unavailable. The scripts under `scripts/office/` are development helpers and are not part of the installed application; the installed application needs neither Node nor Python.

### Use the add-in

- Word: open the **Equations** tab and choose **Insert Equation**, **Edit Equation** or **Calculate Selected Equation**.
- PowerPoint: open the **Equations** tab and choose **Insert Equation**, **Edit Equation** or **Calculate Selected Equation**.

Inserting or editing produces Formularly's own equations: a vector drawing made by Formularly with Formularly's lossless data embedded in the object. Word's and PowerPoint's equation editors never open for these objects, people without Formularly still see and print the equation as drawn, and double-clicking an equation opens it in Formularly for editing. The checklist for a real Word or PowerPoint installation (sideload, insert, double-click, edit, save, reopen) is in [docs/TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md); the automated suites are listed in [docs/TESTING.md](TESTING.md).

The manifests point at `https://localhost:8443`. To host the add-in files on another address (for a shared computer or a remote machine), update the URLs in both manifests and re-upload them, and rebuild the add-in archives in `dist/` with the packaging scripts under `scripts/`.

## Opening .eqe files and formularly:// links

- In the editor, **File → Open…** (Ctrl+O or Cmd+O) or dragging a `.eqe` file onto the canvas loads it. The same file input accepts `.json`, `.tex`, `.xml`, `.mml` and `.eqp` presets. **Save .eqe** (Ctrl+S) or **Export** writes an `.eqe` file back out.
- On Windows, the installer registers a `.eqe` file association, a `formularly://` URL protocol handler, the `Formularly.Equation` OLE class for embedded equations, and Start menu and desktop shortcuts that start `formularly.exe`. Double-clicking an `.eqe` file or following a `formularly://` link opens Formularly or hands the request to the copy that is already running.
- On Linux, the XDG integration registers a desktop entry, the `.eqe` MIME type and the `x-scheme-handler/formularly` scheme, so `xdg-open` and file managers hand `.eqe` files and protocol links to Formularly.
- On macOS, the application bundle declares `.eqe` as a document type and `formularly` as a URL scheme, so Finder and links in other applications open them directly.
- An installed `formularly` command accepts a file or link as its argument or through the `open` subcommand:

  ```bash
  formularly /path/to/equation.eqe
  formularly open /path/to/equation.eqe
  formularly open examples/quadratic-formula.eqe --mode window
  formularly "formularly://new"
  ```

  ```powershell
  formularly "C:\Users\you\equation.eqe"
  formularly open "formularly://edit?file=C%3A%5CUsers%5Cyou%5Cequation.eqe"
  ```

### formularly:// link format

| Link | Action |
|---|---|
| `formularly://new` | Open an empty editor. |
| `formularly://open?file=<path>` | Open an `.eqe` (or `.tex`, `.mml`, image) file from disk. |
| `formularly://edit?file=<path>` | Open a file and load its equation for editing. |
| `formularly://edit?latex=<urlencoded LaTeX>` | Start a new equation from LaTeX. |

Percent-encode the values (spaces as `%20`, Windows backslashes as `%5C`). The link can also carry `id`, `source=word` or `source=powerpoint`, and `mode=panel` or `mode=window` to record where the request came from; the launcher passes them to the editor. Test a link from a terminal:

```bash
xdg-open "formularly://new"          # Linux
open "formularly://new"              # macOS
start formularly://new               # Windows
```

## Per-system notes

### Windows

- The standard MSI installs for every account under `%ProgramFiles%\Formularly` and writes the registry entries under `HKLM`; it asks for administrator rights once through Windows Installer. The script installer still supports a per-user layout under `%LOCALAPPDATA%\Programs\Formularly` and `HKCU` for a single account, and `-MachineWide` for the machine-wide layout; `scripts\windows\install-machine.cmd` is its double-click wrapper.
- Windows ships no `python3` command and Formularly does not need one. If a script or guide on another system mentions Python, it does not apply here.
- The `Formularly.Equation` class is registered as a true COM class: `LocalServer32`, `ProgID`, `VersionIndependentProgID` and `InProcHandler32` are **subkeys** with default string values under `CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}`, and `Formularly.Equation` has a `CLSID` default value. The `LocalServer32` default value is the quoted full path of `formularly.exe`, the same native binary that serves the editor; COM starts it with `/Embedding`, and the server opens the stored equation for editing in Formularly. The standard MSI writes these keys under `HKLM\Software\Classes` and mirrors the class and ProgID into `HKLM\Software\Classes\WOW6432Node`; the script installer can also write the per-user pair under `HKCU\Software\Classes` and its `WOW6432Node` view. The same values can be written from an elevated PowerShell window with `formularly.exe /RegServer /Machine`, or `/RegServer` alone for the per-user layout. The installed `scripts\windows\check-ole.ps1` reports the registration in both views and the HRESULT of `CoGetClassObject(CLSCTX_LOCAL_SERVER)` and `CoCreateInstance` from 64-bit and 32-bit processes.
- If double-clicking an equation or an `.eqe` file stops working after the folder was moved, re-run the installer (or `scripts\windows\install.ps1` with `-MachineWide`) and then `scripts\windows\verify.ps1` with the same option, which checks the registry entries and the registered server program.
- PowerShell can block script files under the default execution policy; call the script with `-ExecutionPolicy Bypass` for that run as shown above, or use the `.cmd` wrapper.
- Behind a proxy, the application itself needs no network access; only the browser you open the editor in is subject to its own proxy settings.

### macOS (Apple Silicon and Intel)

- The application bundle is universal: one `Formularly.app` runs on Apple Silicon and Intel Macs. `uname -m` reports `arm64` or `x86_64`, and a local single-architecture build only runs on the matching processor; use `packaging/macos/build_app.sh --arch universal` to build both.
- If a downloaded application is blocked by Gatekeeper, right-click it and choose **Open**, or clear the quarantine flag:

  ```bash
  xattr -dr com.apple.quarantine /Applications/Formularly.app
  ```

- The certificate trust command uses your login keychain and needs no administrator rights; macOS asks for your login password or Touch ID.
- The application bundle is signed and notarized for distribution; a local build carries the quarantine attribute until you clear it as above. `packaging/macos/register.sh --app /Applications/Formularly.app` re-registers the bundle with LaunchServices after moving it, and `--unregister` removes the registration.

### Linux

- The `.deb` package is built for Debian and Ubuntu. On other distributions, use the AppImage or `packaging/linux/install.sh`.
- AppImages need FUSE 2; on distributions that do not provide it, start the AppImage with `--appimage-extract-and-run`.
- The certificate trust for Chromium, Chrome and Edge uses `certutil` from `libnss3-tools` (or `nss-tools` on Fedora). Firefox has its own certificate store.
- If a packaged desktop build fails to start on a distribution that restricts unprivileged user namespaces, install the `.deb` variant.

### Word and PowerPoint for the web

- Works on any system, including Linux, because everything runs in the browser: the service listens on `127.0.0.1` and the Office web client loads the add-in panes from `https://localhost:8443`.
- The browser must trust the certificate. If a pane is blank or shows a certificate problem, open `https://localhost:8443/office/word-addin/taskpane.html` in a new tab, accept or trust the certificate, and reload Office.
- Clearing browser site data removes sideloaded manifests; upload the manifest again from the add-in dialog.

## Where Formularly stores files

Formularly keeps every file it writes in your user profile, so the program folder can be read-only:

| Purpose | Windows | macOS | Linux |
|---|---|---|---|
| Configuration | `%APPDATA%\Formularly` | `~/Library/Application Support/Formularly` | `~/.config/formularly` |
| Data and certificates | `%LOCALAPPDATA%\Formularly` (certificates in `certificates`) | `~/Library/Application Support/Formularly` (certificates in `certificates`) | `~/.local/share/formularly` (certificates in `certificates`) |
| Cache | `%LOCALAPPDATA%\Formularly\Cache` | `~/Library/Caches/Formularly` | `~/.cache/formularly` |
| Logs | `%LOCALAPPDATA%\Formularly\Logs` | `~/Library/Logs/Formularly` | `~/.local/state/formularly` |
| Temporary files | `%TEMP%\Formularly` | `$TMPDIR/formularly` | `$TMPDIR/formularly` |

Set `FORMULARLY_HOME` to put all of them under one folder (for example on a USB drive), or override individual folders with `FORMULARLY_CONFIG_DIR`, `FORMULARLY_DATA_DIR`, `FORMULARLY_CACHE_DIR`, `FORMULARLY_LOG_DIR`, `FORMULARLY_TEMP_DIR` and `FORMULARLY_TLS_DIR`. `FORMULARLY_TLS_CERT` and `FORMULARLY_TLS_KEY` select an existing certificate pair. [docs/STORAGE.md](STORAGE.md) lists every folder together with every environment override.

## Building from source

The native application is a Cargo workspace at the repository root (`Cargo.toml`, with the crates under `native/crates/`). The JavaScript maths engine lives in `app/js/core` and is bundled into the binary as `native/crates/formularly-js/src/engine_bundle.js`.

Prerequisites: a Rust stable toolchain (`rustup`) and the platform C toolchain (the MSVC build tools with the Windows 10/11 SDK 10.0.26100 or newer on Windows, the Xcode Command Line Tools on macOS, `build-essential` on Linux). The embedded JavaScript runtime (`rquickjs-sys` 0.9) ships ready-made bindings for x86_64 Windows, Linux and macOS and for aarch64 Linux and macOS, so those targets need no libclang; other targets generate the bindings with bindgen and need libclang headers (`libclang-dev` on Linux, or `BINDGEN_EXTRA_CLANG_ARGS` pointing at them). Node 20+ is needed to rebuild the engine bundle or run the JavaScript tests. Python is not needed.

```bash
node scripts/build_js_bundle.mjs      # only after changing app/js/core
cargo build --release
./target/release/formularly --version
./target/release/formularly selftest
```

On Windows the binary is `target\release\formularly.exe`. The engine bundle is already committed, so `cargo build --release` works without Node; `node scripts/build_js_bundle.mjs --check` reports whether the committed bundle matches its sources (the bundler is a dependency-free Node script, no npm packages needed).

| Crate | Where | What it does |
|---|---|---|
| `formularly-core` | `native/crates/formularly-core` | Shared equation model, engine interface, error types and the product version (`PRODUCT_VERSION = "0.4.1.0"`). |
| `formularly-js` | `native/crates/formularly-js` | Runs the bundled `app/js/core` engine in an embedded QuickJS runtime on a dedicated thread. |
| `formularly-picture` | `native/crates/formularly-picture` | Vector and PNG picture output: SVG layout render, deterministic PNG, EMF/WMF writers and picture metadata. |
| `formularly-ooxml` | `native/crates/formularly-ooxml` | Reads and writes `.docx` and `.pptx` packages, own-equation objects, legacy OMML conversion and the document services. |
| `formularly-ole` | `native/crates/formularly-ole` | Compound-file reader/writer and the Windows OLE server for `Formularly.Equation` (started with the COM `/Embedding` switch). |
| `formularly-server` | `native/crates/formularly-server` | HTTP API (health, export, tools, open/handoff, static files, cache headers, TLS) and the MCP server over stdio and HTTP. |
| `formularly-cli` | `native/crates/formularly-cli` | The `formularly` binary: `serve`, `export`, `convert`, `selftest`, `mcp`, `open`, `office`, `examples` and the install helpers. |

Run the test suites with:

```bash
cargo test --workspace
node --test tests/js/*.test.mjs
./target/release/formularly selftest
```

The acceptance packs are under `tests/acceptance` and `tests/chemistry_acceptance`; [docs/TESTING.md](TESTING.md) lists every suite and its command.

The product version is `0.4.1.0` in the application, the CLI output, the documents and the installers. The Cargo manifests use the three-part semver `0.4.1` because Cargo requires three numeric parts; the four-part product version is defined once in `native/crates/formularly-core/src/lib.rs` and printed by `formularly --version`.

## Platform installers and packages

### Windows installer (MSI and scripts)

The standard Windows package is an MSI built by `scripts\windows\build_installer.ps1` (which calls the standard-library generator `scripts\windows\build_msi.py`; no WiX or Python MSI module is needed). It installs for every account under `%ProgramFiles%\Formularly`, writes the registry entries under `HKLM\Software\Classes` and its `WOW6432Node` view, creates Start menu and desktop shortcuts that run `formularly.exe`, and adds Formularly to Installed apps with a working uninstall. The generator checks the PE headers, 64-bit format and target architecture of every executable it packages and refuses Linux ELF files, scripts and other non-Windows programs before writing a package. Building or running the MSI requires no network access. The MSI is unsigned unless a code-signing certificate is configured through `scripts\windows\sign_installer.ps1`; no certificate is included with the source tree.

After installation:

| Path | Contents |
|---|---|
| `<install>\formularly.exe` | The native application and OLE server (`%ProgramFiles%\Formularly` for the MSI; Windows GUI subsystem). |
| `<install>\formularly.com` | Optional console-subsystem launcher (`formularly-console.exe` at build time); typing `formularly` in cmd or PowerShell resolves `.com` before `.exe`, waits, redirects output and returns the exit code. |
| `<install>\formularly-window.exe` | Native window host (WebView2); started by `formularly.exe` for Formularly's own windows. |
| `<install>\formularly-desktop.exe` | Optional desktop shell, when present in the build output. |
| `<install>\app\`, `office\`, `data\`, `examples\` | Web application assets, add-in pages and manifests, data tables and sample documents. |
| `<install>\scripts\windows\` | Copies of `install.ps1`, `uninstall.ps1`, `verify.ps1`, `common.ps1`, `check-ole.ps1` and the `.cmd` wrappers so verification and removal keep working after the source folder is deleted. |
| `<install>\formularly.ico`, `VERSION`, `LICENSE`, `README.md`, `THIRD_PARTY_NOTICES.md` | Icon, installed version and documents. |

Registry values written by the MSI and by the machine-wide script install (`HKLM\Software\Classes` and its `WOW6432Node` view; the per-user script install uses the matching `HKCU\Software\Classes` keys):

| Key | What is written |
|---|---|
| `…\Software\Classes\Formularly.Equation` | Default `Formularly Equation`; `CLSID` default value `{14209B92-0A1B-571E-AF61-84383679BB38}`; `Insertable`; `DefaultIcon`; `Protocol\StdFileEditing\Server`; `Protocol\StdFileEditing\Verb\0` (`&Open`); `Protocol\StdFileEditing\RequestDataFormats`; `Protocol\StdFileEditing\SetDataFormats`; `shell\open\command` (`"<install>\formularly.exe" --open-object "%1"`). |
| `…\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}` | Default `Formularly Equation`; **subkeys** `LocalServer32` (`"<install>\formularly.exe"`, started by COM with `/Embedding`), `DefaultIcon`, `ProgID` (`Formularly.Equation`), `VersionIndependentProgID` (`Formularly.Equation`), `InProcHandler32` (`ole32.dll`), `MiscStatus`, `Verb\0` (`&Open,0,2`), `Verb\1` (`&Edit,0,2`), `AuxUserType\2` (`Equation`), `AuxUserType\3` (`Formularly Equation`), `DataFormats\GetSet\0`…`5`. |
| `…\Software\Classes\.eqe` | Default `Formularly.Equation`. |
| `…\Software\Classes\formularly` | URL protocol handler for `formularly://` links (`URL Protocol` value, `shell\open\command`). |
| `…\Software\Microsoft\Windows\CurrentVersion\Uninstall\Formularly` | Apps and Features entry with display name, version, publisher, icon, install folder and uninstall command (`HKLM` for the MSI and `-MachineWide` script install). |

`scripts\windows\verify.ps1` prints a JSON summary of the checks (version, self-test, registry values; pass `-MachineWide` for a machine-wide installation, `-SkipRegistry` to leave the registry unread, or `-RegistrySnapshot <file>` to compare against a JSON snapshot instead of the live registry). `scripts\windows\uninstall.ps1` removes the shortcuts, the registry keys the installer created and the installation folder; every key is checked against the exact Formularly-owned paths before anything is deleted, so shared parents such as `HKCU\Software`, `HKCU\Software\Classes` and `HKCU\Software\Classes\CLSID` are refused, and the folder is deleted only when it holds `formularly.exe` and `scripts\windows` (a source checkout, link or other folder is refused and left untouched). The script uninstaller asks whether to keep Formularly's local data folders in an interactive run (only an explicit no removes them), removes them in a silent run, and accepts `-KeepData` or `-RemoveData`. The MSI uninstall action is a deferred, impersonated DLL custom action embedded in the package's Binary table: an immediate type 51 action stores the resolved local application data folder and UI level in its CustomActionData while the execution script is written, and the DLL runs at its sequence position in that script after `RemoveFiles`. It asks whether to keep the data in an interactive uninstall (only an explicit no removes it; yes, cancel or closing keeps all three), removes data without asking in a silent uninstall, retries deletion of `%LOCALAPPDATA%\Formularly\ole`, `runtime` and `certificates`, verifies each folder is gone, removes the parent folder only when it is empty, and writes every step to the Windows Installer log and shows failures in plain words. Choosing keep leaves all three folders untouched. Installing, upgrading and uninstalling the MSI first close a running Formularly (an immediate DLL action before `InstallValidate` asks its windows to close, waits up to five seconds and ends what is still running), so no old program keeps running from renamed files; a Formularly started again during the uninstall can still recreate `runtime` or `ole`.

To build and sign the MSI from a checkout:

```powershell
cargo build --release -p formularly-cli -p formularly-desktop -p formularly-window -p formularly-uninstall-ca
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1 -Sign -CertificateThumbprint <thumbprint>
```

`build_installer.ps1` finds `target\release\formularly_uninstall_ca.dll` and embeds it in the MSI Binary table; pass `-RemoveDataBinary <path>` when it is elsewhere or `--remove-data-binary <path>` to `build_msi.py` directly.

`-Sign` signs the binaries supplied with `-Binary`/`-DesktopBinary` and the uninstall helper DLL first and then the MSI, and verifies each with `signtool verify /pa /v`; `-SignBinaries` is implied and still accepted for compatibility. Without a configured certificate the build stops rather than writing an unsigned signature. A temporary certificate used for a signing test must be removed afterwards; no certificate is stored in the repository.

The output defaults to `build\windows\Formularly-<version>-win-x64.msi`; `-Platform arm64` builds the ARM64 package. On Linux the generator runs with `python3 scripts/windows/build_msi.py --help`. The uninstall helper DLL must match the package architecture (`x86_64-pc-windows-msvc` or `x86_64-pc-windows-gnu` for x64, `aarch64-pc-windows-msvc` for arm64); the generator also looks in `target\<triple>\release`. The generator validates each executable as a 64-bit Windows PE program for the selected architecture and refuses Linux ELF files, scripts, 32-bit files and programs for another architecture before writing a package, so build the executables on Windows first. The uninstall helper DLL must match the package architecture (`x86_64-pc-windows-msvc` or `x86_64-pc-windows-gnu` for x64, `aarch64-pc-windows-msvc` for arm64); the generator also looks in `target\<triple>\release`.

### Command line on Windows

`formularly.exe` and `formularly-desktop.exe` are GUI-subsystem programs so Word, PowerPoint, DCOM and the Start menu never open a console window. Their standard-handle setup keeps valid inherited handles (files and pipes from a shell or process helper), attaches to the parent console only when a handle is missing, opens `CONIN$`/`CONOUT$` and installs them with `SetStdHandle`, and uses `NUL` only for missing handles when there is no parent console. Shell waiting follows the PE subsystem: `cmd /c` and batch files wait, while interactive `cmd` needs `start /wait` and PowerShell launches a GUI-subsystem executable asynchronously and does not read its redirected pipe. To print output, redirect to a file, wait and get the exit code from PowerShell, call `formularly` when `formularly.com` is beside `formularly.exe` (PATHEXT prefers `.com`), call `formularly.com` or `formularly.cmd`, pipe the executable (`| Out-String`), or use `Start-Process -Wait -NoNewWindow -RedirectStandardOutput`. Scripts that use `System.Diagnostics.Process` with redirected standard streams can call `formularly.exe` directly.

### Linux packages

`packaging/linux/build_deb.sh` builds `dist/linux/formularly_<version>_<arch>.deb` with `dpkg-deb`; install it with `sudo apt install ./dist/linux/formularly_<version>_<arch>.deb`. `packaging/linux/build_appimage.sh` builds `dist/linux/Formularly-<version>-<arch>.AppImage`, which runs on any glibc distribution with FUSE 2 (or `--appimage-extract-and-run`). Both recipes reuse `packaging/linux/install.sh --destdir` for staging, so the desktop entry, MIME type, URL scheme, icons, AppStream metadata and manual page are identical to a manual `install.sh` run. Both builders check that the executable is a Linux ELF program for the requested architecture, and the `.deb` control file declares the glibc version read from the binary's symbol versions. The `.deb` depends on the WebKitGTK 4.1 runtime (`libwebkit2gtk-4.1-0`) and GTK 3; the AppImage carries `formularly-window` and its `AppRun` stops with a plain message when the host does not have `libwebkit2gtk-4.1-0` instead of opening a browser. Offline computers can use these files directly; see [docs/OFFLINE-INSTALL.md](OFFLINE-INSTALL.md).

### macOS application bundle

`Formularly.app` contains the bundle entry point (`Contents/MacOS/Formularly`), the native executable (`Contents/MacOS/formularly-bin`), the native window host (`Contents/MacOS/formularly-window`), a link helper (`Contents/MacOS/formularly-open`), the web, add-in and data resources in `Contents/Resources`, the icon files `formularly.icns` and `formularly-eqe.icns`, and an `Info.plist` (rendered from `packaging/macos/Info.plist.in`) that declares the `.eqe`/`.fqeq` document types and the `formularly://` URL scheme. `packaging/macos/build_app.sh` assembles the bundle and writes `dist/macos/Formularly.app`; `--arch universal` combines the Apple Silicon and Intel executables and window hosts, `--window-binary`, `--window-arm64` and `--window-x64` select prebuilt window hosts, and `--zip` and `--dmg` write `Formularly-<version>-mac-<arch>.zip` and `Formularly-<version>-mac-<arch>.dmg`. `packaging/macos/sign.sh`, `notarize.sh`, `staple.sh` and `verify.sh` sign, notarize, staple and verify the bundle or disk image; `packaging/macos/register.sh` registers it with LaunchServices.

## Upgrading

1. Install the new version over the old one, or replace `Formularly.app` / the unpacked folder. Your settings, equation library and certificates stay in the per-user folders listed above and are read as before; the data-file format versions are unchanged.
2. From 0.3.0.0: the Python virtual environment and its packages are no longer used. After installing 0.3.0.1 you may delete the old `.venv` folder; nothing in 0.3.0.1 reads it. On macOS, run `packaging/macos/register.sh --app /Applications/Formularly.app` after replacing the bundle.
3. Restart any running instance. Hard-refresh the browser (Ctrl+F5, or Cmd+Shift+R on macOS) so the service worker picks up the new app shell. If the old interface still appears, clear the site data for `127.0.0.1:8000`.
4. Re-register the Office manifests if the add-in files changed: the Windows installer and `scripts/office/sideload.ps1` write the current copies, and `sh scripts/office/sideload.sh install` refreshes the macOS copies. The certificate files in the per-user certificate folder are reused, so trust does not need repeating unless you delete them.
5. The version is shown in the app footer and in the JSON returned by `http://127.0.0.1:8000/api/health`.

## Uninstalling

- **Windows:** open Settings → Apps → Installed apps → **Formularly** → Uninstall, or run `msiexec /x <package.msi>`. The uninstall removes the installed files, shortcuts and registry values, and asks whether to keep Formularly's local data folders under `%LOCALAPPDATA%\Formularly` (`ole`, `runtime`, `certificates`); only an explicit no removes them, and a silent uninstall removes them without asking. The script uninstaller (`scripts\windows\uninstall.ps1` or `scripts\windows\uninstall.cmd`) does the same and accepts `-KeepData`, `-RemoveData` and `-DataDir DIR`. Remove the trusted local certificate separately with `certutil.exe -user -delstore Root localhost` if you no longer need it; settings and history under `%APPDATA%\Formularly` are described in [STORAGE.md](STORAGE.md).
- **macOS:** quit Formularly, run `packaging/macos/register.sh --app /Applications/Formularly.app --unregister`, and delete `/Applications/Formularly.app`. Remove the trusted certificate with `security delete-certificate -c localhost ~/Library/Keychains/login.keychain-db`. Delete `~/Library/Application Support/Formularly`, `~/Library/Caches/Formularly` and `~/Library/Logs/Formularly` if you no longer need them.
- **Linux:** run `./packaging/linux/uninstall.sh` with the prefix used for the installation (or `sudo apt remove formularly` for the `.deb`), or delete the AppImage. Add `--purge` to remove the per-user configuration, cache and state folders as well. Remove the trusted certificate from the NSS database with `certutil -d sql:$HOME/.pki/nssdb -D -n "Formularly localhost"` and from the system store with `sudo rm /usr/local/share/ca-certificates/formularly-localhost.crt && sudo update-ca-certificates`.
- If you installed the PWA, uninstall it from the browser's installed-apps list and clear site data for the local address.

## Scripts and repository helpers

| Command | What it does |
|---|---|
| `cargo build --release` | Build the native application (`target/release/formularly`). |
| `node scripts/build_js_bundle.mjs` | Rebuild the embedded JavaScript engine bundle from `app/js/core`; add `--check` to verify the committed bundle is current. |
| `cargo test --workspace` | Run the Rust test suites. |
| `node --test tests/js/*.test.mjs` | Run the JavaScript test suite. |
| `./target/release/formularly selftest` | Run the built-in self-test. |
| `scripts/windows/build_installer.ps1` | Build the standard per-machine MSI (`-DryRun` validates only; `-Sign` uses the signing hook when a certificate is configured). |
| `scripts/windows/build_msi.py` | Standard-library MSI generator and structural validator (runs on Linux and Windows). |
| `scripts/windows/sign_installer.ps1` | Authenticode signing hook using `signtool.exe` when a certificate is configured (`-DryRun` prints the plan). |
| `scripts/windows/install.ps1` | Script installer from a checkout (per-user by default, `-MachineWide` for all accounts; `-DryRun` validates only). |
| `scripts/windows/verify.ps1` | Check an installation and print a JSON pass/fail summary (`-MachineWide` for a machine-wide installation, `-SkipRegistry` to leave the registry unread, `-RegistrySnapshot FILE` to compare against a JSON snapshot). |
| `scripts/windows/uninstall.ps1` | Remove a script installation (`-KeepData`, `-RemoveData`, `-DryRun`). |
| `packaging/linux/install.sh` | Install the desktop integration for the current user on Linux. |
| `packaging/linux/uninstall.sh` | Remove the Linux desktop integration. |
| `scripts/office/sideload.ps1`, `scripts/office/sideload.sh` | Register or remove the Office add-in manifests. |
| `scripts/build_dist.py` | Rebuild the add-in archives in `dist/`. |
| `scripts/build_examples.mjs` | Rebuild the sample documents and equation files in `examples/` with the native command. |

The scripts under `scripts/` are repository build and packaging helpers. They are not needed to run Formularly; the Windows installer copies its own verification and removal scripts, including `check-ole.ps1`, into `<install>\scripts\windows\`.

## Getting help

- [docs/TROUBLESHOOTING.md](TROUBLESHOOTING.md) lists fixes for common messages and symptoms.
- [docs/WORD-POWERPOINT.md](WORD-POWERPOINT.md) explains how equations are stored and edited in documents.
- [docs/STORAGE.md](STORAGE.md) lists every per-user folder and environment override.
- [docs/OFFLINE-INSTALL.md](OFFLINE-INSTALL.md) covers computers without network access.
- [docs/TESTING.md](TESTING.md) lists the automated suites; [docs/TEST-PLAN-WORD-POWERPOINT.md](TEST-PLAN-WORD-POWERPOINT.md) is the per-system checklist for real Word and PowerPoint.
- [docs/SIGNING.md](SIGNING.md) describes how release files are signed and verified; [docs/ICONS.md](ICONS.md) describes the icon pipeline.
