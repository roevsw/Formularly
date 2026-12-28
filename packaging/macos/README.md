# Formularly on macOS

This directory contains the macOS application bundle, launcher and signing
scripts for the native Formularly application. The application is a Rust
executable that serves the JavaScript editor, calculator, chemistry engines and
Office add-ins; Python is not required to build or run the bundle.

The bundle is a universal application: the same `Formularly.app` runs on Apple
Silicon and Intel Macs with macOS 11 or newer.

## Files

| File | Purpose |
| --- | --- |
| `build_app.sh` | Assembles `Formularly.app` from the native executable and `app/`, `office/` and `data/` |
| `Info.plist.in` | Property list template with the version, bundle identifier, URL scheme and document type placeholders |
| `Info.plist` | Rendered property list for the current product version |
| `common.sh` | Shared shell helpers sourced by the scripts |
| `Formularly.command` | Double-click launcher that starts the native executable in Terminal |
| `launcher/Formularly` | Shell entry point inside the bundle (`CFBundleExecutable`) |
| `launcher/formularly-open` | Helper that forwards `formularly://` links and equation files to the bundled command |
| `launcher/Formularly.swift` | Optional AppKit entry point that handles LaunchServices URL and document events |
| `launcher/FormularlyURLHandler.applescript` | Equivalent handler for script-based application wrappers |
| `sign.sh` | Signs nested code and the bundle with `codesign`, then verifies the signature |
| `notarize.sh` | Submits a signed artifact to `notarytool` and staples the ticket |
| `staple.sh` | Staples and validates a notarization ticket |
| `verify.sh` | Checks signatures, Gatekeeper assessment and stapled tickets |
| `register.sh` | Registers or unregisters the bundle with LaunchServices |
| `install-office.sh` | Copies the generated AppleScript/JavaScript hooks into the Word and PowerPoint Application Scripts folders and the VBA projects into Formularly's Office support folder |
| `formularly.icns`, `formularly-eqe.icns` | Application and equation document icons |

## Requirements

Building the executable needs a Rust toolchain. Creating the universal binary
needs the two Apple targets:

```sh
rustup target add aarch64-apple-darwin x86_64-apple-darwin
```

Signing, notarization and DMG creation run on macOS with the Xcode command line
tools (`codesign`, `spctl`, `xcrun`, `ditto`, `hdiutil`, `lipo`, `pkgutil`).
The optional AppKit entry point is compiled with `swiftc`; without it the
bundle uses the shell entry point, which starts the same executable and serves
the same web interface.

## Build the application bundle

From the project root:

```sh
packaging/macos/build_app.sh
```

The script reads the product version from
`native/crates/formularly-core/src/lib.rs`, builds the `formularly-cli` release
binary with Cargo, renders `Info.plist` and writes
`dist/macos/Formularly.app`.

Useful options:

```sh
packaging/macos/build_app.sh --binary target/release/formularly
packaging/macos/build_app.sh --output dist/macos --version 0.4.1.0
packaging/macos/build_app.sh --arch universal \
    --arm64 dist/arm64/formularly --x64 dist/x64/formularly
packaging/macos/build_app.sh --arch universal --zip --dmg
packaging/macos/build_app.sh --shell-launcher
packaging/macos/build_app.sh --swift-launcher
packaging/macos/build_app.sh --dry-run
```

- `--binary PATH` uses an existing executable instead of running Cargo.
- `--arm64` and `--x64` combine two single-architecture executables with `lipo`.
  Without them, `--arch universal` builds both Rust targets and combines them.
- `--zip` writes `dist/macos/Formularly-<version>-mac-<arch>.zip` with `ditto`.
- `--dmg` writes `dist/macos/Formularly-<version>-mac-<arch>.dmg` with `hdiutil`.
- `--shell-launcher` and `--swift-launcher` choose the bundle entry point; the
  default uses `swiftc` when it is installed and the shell entry point otherwise.
- `--dry-run` prints the plan and commands without writing files.

The bundle layout is:

```
Formularly.app/
  Contents/
    Info.plist
    PkgInfo
    MacOS/
      Formularly          entry point (compiled AppKit launcher or shell script)
      formularly-bin      native Rust executable
      formularly-window   native window host (WKWebView)
      formularly-open     forwards links and documents to the command
    Resources/
      app/                web application and JavaScript engines
      office/             Word and PowerPoint add-ins
      data/               element, reaction and calculator data
      formularly.icns
      formularly-eqe.icns
      LICENSE
      README.md
```

The entry point exports `FORMULARLY_ROOT` pointing at `Contents/Resources`, so
the native executable finds `app/`, `office/` and `data/` wherever the bundle
is moved. An existing `FORMULARLY_ROOT` value is preserved. The entry point
also drops the `-psn_` process serial argument that LaunchServices adds to
bundled executables. Commands and options go to the native executable, with its
output and exit code:

```sh
Formularly.app/Contents/MacOS/Formularly --version
Formularly.app/Contents/MacOS/Formularly serve --port 8000
```

## Launchers

`Formularly.command` starts the bundled executable in a Terminal window so the
server address and any startup error stay visible. It looks for `Formularly.app`
next to itself, in `dist/macos/`, in `/Applications` and in `~/Applications`,
and for a native `formularly` executable in the project's `target/release`
directory.

```sh
open packaging/macos/Formularly.command            # double-click equivalent
packaging/macos/Formularly.command --version
packaging/macos/Formularly.command --port 9000
packaging/macos/Formularly.command ~/Documents/equation.eqe
packaging/macos/Formularly.command --app-mode --port 9000
packaging/macos/Formularly.command --print-command --version
```

| Variable | Effect |
| --- | --- |
| `FORMULARLY_BIN` | Runs the named executable instead of searching |
| `FORMULARLY_APP` | Chooses the application bundle to use |
| `FORMULARLY_ROOT` | Points the executable at a different `app/`/`office/`/`data/` folder |

`--app-mode` (or `--open`) starts the bundle through `open -a`; the default
runs the executable directly in Terminal. `--console` is the default and is
accepted for symmetry with `--app-mode`. `--print-command` prints the command
that would run and exits. When startup fails the window stays open so the
message can be read; in a non-interactive shell the script exits with the
command's status without waiting.

Inside the bundle, `formularly-open` accepts `open URL`, `open-file PATH` or a
single `formularly://`, `http://`, `https://`, `file://` or filesystem path and
calls the matching `formularly` subcommand.

## Install and first launch

Copy the bundle to `/Applications` or `~/Applications`:

```sh
ditto Formularly.app /Applications/Formularly.app
```

Builds that were not notarized are blocked by Gatekeeper when downloaded from
the internet. For a local build, remove the quarantine attribute once:

```sh
xattr -dr com.apple.quarantine /Applications/Formularly.app
```

The bundle declares `LSMinimumSystemVersion` 11.0, high-resolution rendering,
a single instance, the `formularly://` URL scheme, the
`com.formularly.equation` document type for `.eqe` and `.fqeq` files and the
`org.formularly.equation` clipboard payload type. Both architectures are
included in a universal build; no separate registration is needed per
architecture.

## Register the bundle

LaunchServices reads the declarations from `Info.plist`. After copying or
rebuilding the bundle, register it explicitly:

```sh
packaging/macos/register.sh --app /Applications/Formularly.app
packaging/macos/register.sh --app /Applications/Formularly.app --dry-run
packaging/macos/register.sh --app /Applications/Formularly.app --unregister
```

The script validates the property list with `plutil -lint` and calls
`lsregister -f` (or `-u` to unregister). Test the registration with:

```sh
open "formularly://edit?latex=x%5E2%20%2B%201"
open -a /Applications/Formularly.app --args ~/Documents/equation.eqe
open ~/Documents/equation.eqe
```

If Finder keeps an old association, unregister the bundle, register it again
or run `touch /Applications/Formularly.app`.

## Office hooks for Word and PowerPoint

Word and PowerPoint for Mac do not host third-party OLE servers, so the macOS
edit route uses the generated VBA projects with `AppleScriptTask` hooks:

* **Word** — `Formularly.bas`, `FormularlyEvents.cls` and
  `FormularlyRibbon.xml` handle `Application.WindowBeforeDoubleClick`, start an
  editing session on the local service and rewrite the picture, alternative
  text and `customXml` part in place when Formularly reports Update. The
  template also routes Command+V to its paste command, which inserts an
  editable equation when the pasteboard holds `org.formularly.equation` and
  otherwise performs the normal paste.
* **PowerPoint** — `FormularlyPowerPoint.bas`,
  `FormularlyPowerPointEvents.cls` and `FormularlyPowerPointRibbon.xml` handle
  `Application.WindowBeforeDoubleClick` the same way and add a **Paste
  Equation** command on the Formularly tab (PowerPoint for Mac has no macro
  key-binding API).

The bundle places the generated files under
`Contents/Resources/office/mac/` (`FormularlyWord.applescript`,
`FormularlyPowerPoint.applescript`, `FormularlyClipboard.js`, `vba/` and
`powerpoint-mac/`). Install the hooks after building the bundle:

```sh
packaging/macos/install-office.sh --app /Applications/Formularly.app
packaging/macos/install-office.sh --app /Applications/Formularly.app --dry-run
packaging/macos/install-office.sh --app /Applications/Formularly.app --uninstall
```

The script copies the scripts into
`~/Library/Application Scripts/com.microsoft.Word/` and
`~/Library/Application Scripts/com.microsoft.Powerpoint/` and the VBA sources
into `~/Library/Application Support/Formularly/Office/`. Import the Word
modules into a macro-enabled template (`Formularly.dotm`) in the Word Startup
folder (`~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word`)
and the PowerPoint modules into a `.ppam` add-in loaded from **Tools >
PowerPoint Add-ins**. A ready `Formularly.dotm` or
`FormularlyPowerPoint.ppam` placed in the bundle's `office/mac/vba` or
`office/mac/powerpoint-mac` folder is copied into those locations by the
install script.

The macOS pasteboard reader and writer are part of the native executable. Paste
in Formularly reads a copied equation through `/api/clipboard/equation` and
text from other programs through `/api/clipboard/text`. Copy
(`/api/clipboard/copy`) builds `org.formularly.equation`, a PNG with the
payload in `iTXt`, an SVG with the payload in `<metadata>`, a TIFF rendering,
HTML, RTF, plain text and LaTeX. The scripts, VBA projects, plist declarations
and endpoint behaviour are covered by generated-source, HTTP and dry-run
tests; the hooks and the pasteboard writer have not been executed in Word or
PowerPoint for Mac.

## Sign

`sign.sh` signs nested libraries, frameworks, helper applications and Mach-O
executables inside `Contents/MacOS`, then the bundle itself with the hardened
runtime (`--options runtime`) and a secure timestamp. The identity comes from
`FORMULARLY_MACOS_IDENTITY` or `--identity`; entitlements are optional.

```sh
export FORMULARLY_MACOS_IDENTITY="Developer ID Application: Formularly (TEAMID)"
packaging/macos/sign.sh /Applications/Formularly.app
packaging/macos/sign.sh --identity "$FORMULARLY_MACOS_IDENTITY" \
    --entitlements /path/entitlements.plist Formularly.app
packaging/macos/sign.sh --dry-run --identity "$FORMULARLY_MACOS_IDENTITY" Formularly.app
```

Useful options are `--no-timestamp` for local testing, `--no-verify` to skip
the post-signing check and `--assess` to add the `spctl` Gatekeeper
assessment. The signature can be inspected with:

```sh
codesign -dv --verbose=4 Formularly.app
codesign --verify --deep --strict --verbose=2 Formularly.app
```

Select the identity with `security find-identity -v -p codesigning`.

## Notarize

Notarization uses `xcrun notarytool`. Store a keychain profile once, or use an
App Store Connect API key:

```sh
export FORMULARLY_NOTARY_PROFILE=formularly-notary   # keychain profile name
# or
export FORMULARLY_NOTARY_KEY_PATH=/path/AuthKey_ABC123.p8
export FORMULARLY_NOTARY_KEY_ID=ABC123
export FORMULARLY_NOTARY_ISSUER=00000000-0000-0000-0000-000000000000
```

Then submit the signed artifact:

```sh
packaging/macos/notarize.sh Formularly.app
packaging/macos/notarize.sh --profile "$FORMULARLY_NOTARY_PROFILE" Formularly.app
packaging/macos/notarize.sh --key "$FORMULARLY_NOTARY_KEY_PATH" \
    --key-id "$FORMULARLY_NOTARY_KEY_ID" --issuer "$FORMULARLY_NOTARY_ISSUER" \
    Formularly-0.4.1.0-mac-universal.dmg
packaging/macos/notarize.sh --dry-run --profile formularly-notary Formularly.app
```

A `.app` bundle is wrapped in a temporary zip with `ditto` for submission and
then stapled; `.dmg` and `.pkg` files are submitted directly. The script waits
for the result, then runs `staple.sh` unless `--no-staple` is given. Zip
archives cannot be stapled; staple the `.app`, `.dmg` or `.pkg` instead. Keep the
`.p8` file outside the project and readable only by the build account.

## Staple and verify

```sh
packaging/macos/staple.sh Formularly.app
packaging/macos/staple.sh --verify Formularly.app
packaging/macos/verify.sh Formularly.app
packaging/macos/verify.sh --stapled Formularly.app
packaging/macos/verify.sh --stapled Formularly-0.4.1.0-mac-universal.dmg
```

`staple.sh` runs `xcrun stapler staple` followed by `xcrun stapler validate`;
`--verify` only validates. `verify.sh` runs `codesign --verify --deep --strict`
and `spctl -a -vvv -t exec` for a bundle, `codesign --verify` and `spctl -t
open` for a disk image, and `pkgutil --check-signature` for an installer; with
`--stapled` it also runs `xcrun stapler validate`. Each of these scripts accepts
`--dry-run` and prints the exact commands that would run.

## Tests

The script suite is part of the repository tests:

```sh
python3 -m unittest tests.test_macos_packaging -v
```

It checks shell syntax with `bash -n`, runs `shellcheck` when it is installed,
renders the property list and compares it with the checked-in copy, assembles a
bundle with a stub executable, exercises the launchers, the Office hook
installer and every signing, notarization, stapling, verification and
registration command through their `--dry-run` paths and with stand-in tools
on `PATH`. The signed and notarized outputs themselves require macOS and are
not produced by the suite.

## Troubleshooting

| Symptom | Suggested check |
| --- | --- |
| Finder says the app is damaged | Remove the quarantine attribute for a local build; for distribution use `sign.sh`, `notarize.sh` and `staple.sh` |
| Finder opens the wrong application for `.eqe` | Run `register.sh --app /Applications/Formularly.app` and check the bundle is in `/Applications` |
| `formularly://` links do nothing | Register the bundle, then confirm `Info.plist` lists the scheme and `lsregister -dump` shows the bundle |
| `codesign` reports nested code is unsigned | Sign through `sign.sh` so `Contents/Frameworks`, helper apps and `Contents/MacOS/formularly-bin` are signed before the bundle |
| Notarization rejects the bundle | Verify with `codesign --verify --deep --strict --verbose=2` and `spctl -a -vvv -t exec` before submitting |
| Wrong architecture or a Rosetta request | Build with `--arch universal` and check with `lipo -archs Formularly.app/Contents/MacOS/formularly-bin` |
| Port already in use | Pass `--port 9000` or another free port; an explicit occupied port is reported |
