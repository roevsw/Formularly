# Formularly for Windows

The Windows package installs the native Formularly executables without a Python
environment. The standard package is a Windows Installer database (`.msi`)
that installs for every account under `%ProgramFiles%\Formularly`, writes the
`Formularly.Equation` OLE class machine-wide in both registry views, creates
Start menu and desktop shortcuts, and adds Formularly to Installed apps with a
working uninstall. The PowerShell scripts remain available for checkout
installs, per-user installs, verification and repair.

## Build the MSI

The MSI contains real Windows programs. `build_msi.py` reads and validates the
PE header of every executable it packages (`formularly.exe`,
`formularly-desktop.exe` and the console launcher): Linux ELF files, scripts,
32-bit files, files without a complete PE header and executables for another
processor architecture are refused with an error naming the file before a
package is written. Build the executables on Windows first; a Linux build of
`target/release/formularly` cannot be passed under a `.exe` name.

Build the native executables first (from the checkout):

```powershell
cargo build --release -p formularly-cli -p formularly-desktop
```

Then build the installer:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1
```

The build script runs the standard-library generator `scripts\windows\build_msi.py`
(no WiX, `msitools` or `msilib` dependency) and writes
`build\windows\Formularly-<version>-win-x64.msi` by default. The generator
script is also available on its own and runs with any Python 3.10 or newer;
it still needs the Windows executables built on Windows:

```bash
python3 scripts/windows/build_msi.py \
  --source-dir . \
  --binary target/release/formularly.exe \
  --desktop-binary target/release/formularly-desktop.exe \
  --output build/windows/Formularly-0.4.1.0-win-x64.msi
```

The MSI installs:

| Path | Contents |
| --- | --- |
| `<install>\formularly.exe` | Native application and OLE server (Windows GUI subsystem). |
| `<install>\formularly.com` | Console-subsystem launcher built as `formularly-console.exe` when present; `formularly` in cmd/PowerShell resolves `.com` before `.exe`, waits for the program and returns its exit code. |
| `<install>\formularly-desktop.exe` | Desktop shell, when present in the build output. |
| `<install>\formularly-window.exe` | Native window host (WebView2), when present in the build output. |
| `<install>\app\`, `office\`, `data\`, `examples\` | Web application, add-in pages, data tables and samples. |
| `<install>\scripts\windows\` | `install.ps1`, `uninstall.ps1`, `verify.ps1`, `common.ps1`, `check-ole.ps1`, the `.cmd` wrappers and this document. |
| `<install>\formularly.ico`, `VERSION`, `LICENSE`, `README.md`, `THIRD_PARTY_NOTICES.md` | Icon, version stamp and documents. |

The installer writes the `Formularly.Equation` ProgID and the CLSID (including
`LocalServer32`, `ProgID`, `VersionIndependentProgID`, `InProcHandler32`, the
`Verb` subkeys and the `DataFormats\GetSet` entries) under
`HKLM\Software\Classes` and its `WOW6432Node` view, registers `.eqe` and the
`formularly://` protocol, creates Start menu and desktop shortcuts that run
`formularly.exe` (the same program as the `formularly` command), and records
Add/Remove Programs properties. Every registry value and shortcut that names
the executable uses `[INSTALLDIR]` (a Windows Installer formatted string) or
the `INSTALLDIR` directory key, so an installation on another drive or an
`INSTALLDIR=...` override on the `msiexec` command line is followed by all
registration. The MSI installs for all users, needs administrator rights once
(the standard Windows Installer elevation dialog), and appears in Settings ->
Apps -> Installed apps.

### Upgrading and versions

The MSI has an `Upgrade` table with the shared `UpgradeCode` and schedules
`FindRelatedProducts` before `RemoveExistingProducts` (between
`InstallValidate` and `InstallInitialize`), so installing a newer version over
an older one removes the old product, writes the new files and registration and
keeps `%LOCALAPPDATA%\Formularly` data. Because Windows Installer compares only
the first three version fields in the Upgrade table, a small script custom
action reads the exact installed version (`VersionString`, including the fourth
field) before `LaunchConditions`: installing the same version, or an older
package over a newer installed one, stops with a plain LaunchCondition message
instead of downgrading.

Shortcuts start `formularly.exe`, the program named in the installation guide
for the Start menu and the `formularly` command. `formularly-desktop.exe` is an
optional shell built from the same native workspace and starts the native window host
window launching path.

### A running Formularly is closed first

Installing, upgrading and uninstalling all close a running Formularly before
any file is replaced or removed. Formularly's programs do not answer the
Windows Restart Manager, so without this Windows Installer renamed their open
files and left the old programs running until the next restart. The immediate
DLL action `FormularlyCloseRunning` (in `FormularlyRemoveData.dll`, sequenced
after `FindRelatedProducts` and before `InstallValidate`) looks for programs
started from the installation folder and from the folder of an older version
the upgrade removes (a folder is only used when it holds `formularly.exe`). It
asks each Formularly window to close, waits up to five seconds, and ends
whatever is still running. The editor keeps its draft as you type, so the
equation is there again when Formularly starts. Every step is written to the
installer log as `Formularly close: ...`; a program it cannot close is logged
and left to Windows Installer, and the action never stops the installation.

### Uninstall and local data

Uninstall from Settings -> Apps -> Installed apps -> **Formularly** -> Uninstall
or with `msiexec /x <package.msi>`. Windows Installer removes the installed
files, shortcuts and registry values it wrote. A deferred DLL custom action, sequenced
after `RemoveFiles` and before `InstallFinalize`, removes Formularly's local
data folders under `%LOCALAPPDATA%\Formularly` (`ole`, `runtime` and
`certificates`): in an interactive uninstall it asks whether to keep the data
(only the explicit "No" removes it; "Yes" or closing the dialog keeps all
three), and in a silent uninstall (`msiexec /qn`) it removes the data without
asking. Each folder is deleted with retries, checked again afterwards, and
any folder that still exists is logged and shown in plain words. The action
never touches files outside those three folders.

The uninstall log can show the folders removed while they exist again later:
a Formularly started again during or after the uninstall recreates `runtime`
(and `ole` when an object is opened), and the test suites used to create
`certificates`/`runtime`/`ole` in the real per-user folder. Tests now use
temporary folders, and the action reports anything it truly could not delete
instead of claiming success.

### Signing

`scripts\windows\sign_installer.ps1` signs an MSI or executable with
`signtool.exe` (Authenticode, SHA-256, RFC 3161 timestamp when
`-TimestampUrl` is non-empty) when a certificate is configured with
`-CertificateThumbprint` or `-PfxPath`/`-PfxPassword`, then checks every file
with `signtool verify /pa /v`. `build_installer.ps1 -Sign` signs the
executables supplied with `-Binary` and `-DesktopBinary` first and then the
MSI (the `-SignBinaries` switch is implied and still accepted for older
commands):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1 `
  -Sign -CertificateThumbprint 0123456789ABCDEF0123456789ABCDEF01234567
```

No code-signing certificate is included in the repository or the build
environment, and neither script creates or invents a signature. Without a
configured certificate the MSI is unsigned; Windows SmartScreen may show the
usual warning for an unknown publisher. Pass `-DryRun` to `sign_installer.ps1`
or `build_installer.ps1` to print the signing plan without touching signtool
or a certificate. Tests may create a temporary certificate outside the
repository and delete it afterwards; no certificate is stored in the tree.

### Command line on Windows

`formularly.exe` and `formularly-desktop.exe` intentionally keep the Windows
GUI subsystem so Word, PowerPoint, DCOM and the Start menu never open a console
window. The standard-I/O setup in `formularly-core` preserves valid inherited
handles (redirected files and pipes), attaches to the parent console only when
a handle is missing, opens `CONIN$`/`CONOUT$` and installs them with
`SetStdHandle` after attaching, and uses `NUL` only for missing handles when no
parent console exists.

Shell waiting rules are decided by the PE subsystem: `cmd /c` and batch files
wait for a GUI-subsystem program, but an interactive `cmd` does not wait unless
`start /wait` is used; PowerShell launches GUI-subsystem programs
asynchronously and does not read their redirected output pipes. For every
command to print output, redirect to a file, wait and return its exit code:

- in cmd and batch files, use `formularly.com` or `formularly.cmd` (the batch
  wrapper waits), or run `cmd /c formularly.exe ...`;
- in PowerShell, type `formularly` when `formularly.com` is beside
  `formularly.exe` (PATHEXT resolves `.com` before `.exe`), or call
  `formularly.com`, `formularly.cmd`, `Start-Process -Wait -NoNewWindow
  -RedirectStandardOutput`, or pipe the GUI executable (`| Out-String`);
- in scripts launched by .NET/PowerShell process helpers with redirected
  standard streams, `formularly.exe` itself works because its valid inherited
  handles are now preserved.

`formularly-console.exe` is built by `cargo build --release -p formularly-cli`;
the MSI and script installer install it as `formularly.com`.

### Preview the MSI

```bash
python3 scripts/windows/build_msi.py --dry-run --binary target/release/formularly.exe
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1 -DryRun
```

`-DryRun` validates the complete package (files, cabinet contents, registry
values, shortcuts, summary metadata and sequence table) and prints its summary
without writing the MSI or touching the system.

## Script installation

The PowerShell script installer copies the same payload into either
`%LOCALAPPDATA%\Programs\Formularly` (default) or `%ProgramFiles%\Formularly`
with `-MachineWide` from an elevated PowerShell window. Registry values are
written and removed through the .NET `Microsoft.Win32.RegistryKey` API rather
than PowerShell's registry provider, so default values, `REG_SZ` strings and
`REG_DWORD` values keep their exact kinds and a failure is reported with its
real error message. The plan and its safety checks are unchanged.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -MachineWide
```

`scripts\windows\install-machine.cmd` is the double-click wrapper for the
machine-wide script install. If a per-user script installation is present as
well, uninstall it first: when both registrations are visible, the `HKCU`
entries take precedence.

### Preview the script plan

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1 -DryRun -PlanFile plan.json
```

`-DryRun` only prints the plan (or writes it to `plan.json`); it creates no
folders, copies no files, changes no registry key and starts no process.
Add `-MachineWide` to preview the machine-wide plan; elevation is not needed
to print the plan.

### Script options

| Option | Effect |
| --- | --- |
| `-SourceDir DIR` | Checkout containing `app/`, `data/`, `office/`, `examples/` and `native/`. |
| `-InstallDir DIR` | Destination folder (default `%LOCALAPPDATA%\Programs\Formularly`, or `%ProgramFiles%\Formularly` with `-MachineWide`). |
| `-Binary FILE` | `formularly.exe` to install (default `target\release` or `native\target\release`). |
| `-DesktopBinary FILE` | Optional `formularly-desktop.exe`. |
| `-MachineWide` | Install under `%ProgramFiles%\Formularly` and register the class and ProgID under `HKLM\Software\Classes` (and `WOW6432Node`). Requires an elevated PowerShell window. |
| `-NoShortcuts`, `-NoDesktopShortcut`, `-NoStartMenuShortcut` | Skip shortcut creation. |
| `-NoAssociations`, `-NoProtocol` | Skip the `.eqe` association or the `formularly://` protocol. |
| `-NoUninstallEntry`, `-NoLaunch`, `-SkipVerify`, `-SkipSelftest` | Skip the named step. |
| `-DryRun`, `-PlanFile FILE`, `-DryRunRoot DIR` | Print or save the installation plan without changing the system. |
| `-LogFile FILE` | Append installer errors and progress messages to a UTF-8 log file. |

## Check the COM registration

`scripts\windows\check-ole.ps1` is installed in
`<install>\scripts\windows\check-ole.ps1`. It reads the class keys in both
registry views (64-bit and 32-bit) and calls `CLSIDFromProgID`,
`ProgIDFromCLSID`, `CoGetClassObject(CLSCTX_LOCAL_SERVER)` and
`CoCreateInstance` from a 64-bit PowerShell process and again from the 32-bit
Windows PowerShell. It prints each HRESULT with its duration and the server
process it started, and stops any process it started. Run it from a normal
(non-elevated) PowerShell window; `-NoLaunch` only reads the registry and the
lookups, and `-Json` prints the report as JSON.

The `LocalServer32` value is the quoted full path of `formularly.exe`. COM
starts the server with `/Embedding`; the executable also accepts `-Embedding`
and `--ole-server`, and keeps the class factory registered while an equation
is open. The executable can write the same values itself when started as
`formularly.exe /RegServer /Machine` from an elevated PowerShell window (or
`/RegServer` for the per-user layout; `/UnregServer` with the same option
removes them).

## PowerShell 5.1 compatibility

Every script in `scripts/` declares `#requires -Version 5.1` and avoids
PowerShell 7 syntax, commands and automatic variables and .NET APIs that are
missing from .NET Framework 4.8. `scripts\windows\check-scripts.ps1` parses
each script with the PowerShell AST and reports incompatible syntax, commands,
parameters, types and unsafe removal or registry-provider patterns; it exits 0
only when the report is empty:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\check-scripts.ps1
```

`scripts\windows\check-target.sh` compile-checks the native workspace and its
test targets for a Windows Rust target from a Unix host (for example
`bash scripts/windows/check-target.sh x86_64-pc-windows-gnu`) when the target
standard library and its C compiler are installed.

## Verify

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\verify.ps1
```

checks the installed executable (`--version` and `selftest`), and the class
registration when run on Windows, and prints a JSON result. Pass
`-MachineWide` to check the `%ProgramFiles%` installation and the
`HKLM\Software\Classes` values (both the native and `WOW6432Node` views).
Pass `-SkipRegistry` to leave the registry unread, or `-RegistrySnapshot FILE`
to compare the expected values against a JSON file (a list of
`{Key, Name, Value}` entries, or an object with a `registry` list such as an
installation plan) instead of the live registry. Both options work on any
operating system, so a check of a temporary folder never depends on the
machine's own registration. The result contains `registryChecked`,
`registrySource` (`live`, `snapshot`, `skipped` or `unavailable`) and
`registryProblems`.

## Uninstall the script installation

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall.ps1
```

or `scripts\windows\uninstall.cmd`. It removes the installed files, the
registered classes, the uninstall entry and the shortcuts. Pass `-DryRun` to
print what would be removed, and `-MachineWide` from an elevated PowerShell window to
remove a machine-wide installation. `-KeepData` keeps the local data folders,
`-RemoveData` removes them without asking, and an interactive run asks before
removing them; a silent run removes them. `-DataDir DIR` selects another
`Formularly` data folder for a disposable test.

The remover accepts only the exact Formularly-owned registry keys it created;
shared parents such as `HKCU\Software`, `HKCU\Software\Classes`,
`HKCU\Software\Classes\CLSID`, their `HKLM` counterparts and any key belonging
to another program are refused before a single value is deleted. Before the
installation folder is deleted it must contain `formularly.exe` and a
`scripts\windows` folder; any other folder, a source checkout, a link or
junction, a filesystem root and shared folders such as the user profile are
refused and left untouched. The `-DryRun` plan reports
`isFormularlyInstallation` for the folder and lists the local data folders.

## Opening equations from Word and PowerPoint

The `Formularly.Equation` class is registered with `LocalServer32` pointing at
the installed `formularly.exe`; Windows starts it with `/Embedding`, and the
built-in OLE server opens the clicked equation in Formularly. The class also
handles `--open-object` for `.eqe` files and the `formularly://` protocol.

## Files

| File | Purpose |
| --- | --- |
| `build_installer.ps1` | Build the MSI (and optionally sign it) from a checkout. |
| `build_msi.py` | Standard-library MSI generator, Windows PE executable validation (refuses Linux ELF and other non-Windows files) and structural validator; runs on Linux and Windows. |
| `msi_format.py` | MSI compound-file, table, summary, cabinet and validation support used by `build_msi.py`. |
| `sign_installer.ps1` | Authenticode signing hook using `signtool.exe` when a certificate is configured. |
| `install.ps1`, `install.cmd` | Script installer and its launcher. |
| `install-machine.cmd` | Launcher for the machine-wide script install (`install.ps1 -MachineWide`). |
| `uninstall.ps1`, `uninstall.cmd` | Script uninstaller and its launcher. |
| `uninstall-machine.cmd` | Launcher for the machine-wide script uninstall (`uninstall.ps1 -MachineWide`). |
| `verify.ps1` | Version, self-test and registration check; prints JSON (`-MachineWide`, `-SkipRegistry`, `-RegistrySnapshot FILE`). |
| `check-ole.ps1` | Registry-view and COM activation probe, installed with the application. |
| `check-scripts.ps1` | Windows PowerShell 5.1 compatibility and static-safety checker for the PowerShell scripts (`-Path DIR`, `-Json`). |
| `check-word.ps1` | Reads how Microsoft Word sees the embedded OLE objects in a document (`OLEFormat.ProgID`, `ClassType`, Protected View state; `-ControlDocument`, `-EnableEditing`, `-Json`). |
| `common.ps1` | Shared helpers: source/version lookup, plan, registry entries, registry API access, snapshot comparison, local data cleanup, installation markers and the removal allow-list. |
| `payload/formularly.ico` | Installer icon. |
| `tests/test_windows_package.py` | PowerShell and MSI tests (run with `python3 -m unittest` or `pytest`). |
