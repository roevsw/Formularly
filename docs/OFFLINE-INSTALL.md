# Offline installation

Formularly 0.4.1.0 is a native application. Each download — the Windows
installer, the macOS disk image, the Linux packages — contains the native
program, the JavaScript maths engine and the web application assets, so it
installs and runs on a computer with **no network access**. Nothing is fetched
during installation or on first start, and no Python, Node.js or package
manager is needed on the target computer.

This page explains which file to copy to the offline computer, how to verify
it, and how to build Formularly from source when the build computer is offline
as well.

## Release files

| System | File | Notes |
|---|---|---|
| Windows 10/11 x64 | `Formularly-0.4.1.0-win-x64.msi` | Standard per-machine MSI; asks for administrator rights once; unsigned unless a code-signing certificate is configured. |
| Windows portable | `Formularly-0.4.1.0-win-x64.zip` | Extract and run `formularly.exe`. |
| macOS Apple Silicon and Intel | `Formularly-0.4.1.0-mac-universal.dmg` (or `.zip`) | Universal `Formularly.app` that runs on both architectures. |
| Linux x86_64 | `Formularly-0.4.1.0-linux-x64.AppImage` | Runs on glibc distributions; FUSE 2 or `--appimage-extract-and-run`. |
| Linux x86_64 | `Formularly-0.4.1.0-linux-x64.deb` | Debian/Ubuntu package; `sudo apt install ./file.deb`. |
| Linux aarch64 | Built from source with `packaging/linux/build_appimage.sh --arch aarch64` and `packaging/linux/build_deb.sh --arch arm64` | ARM64 builds are produced by the same recipes. |
| Any (source) | `Formularly-0.4.1.0-source.zip` | Complete source tree, including the committed JavaScript engine bundle. |
| Checksums | `SHA256SUMS`, `SHA512SUMS` | Hashes of every release file. |
| Signatures | `SHA256SUMS.asc` / `.minisig`, `SHA512SUMS.asc` / `.minisig` | Detached signatures over the checksum files; see [SIGNING.md](SIGNING.md). |

The release files are built for one processor architecture each. `uname -m`
on macOS and Linux, or `echo %PROCESSOR_ARCHITECTURE%` in a Windows terminal,
tells you which one you have.

## Copy and verify

1. On a computer with network access, download the files for the target
   computer from the release page.
2. Copy them across with a USB drive, a shared folder or the local network.
3. Verify the checksums before installing.

   **Windows (PowerShell):**

   ```powershell
   Get-FileHash -Algorithm SHA256 .\Formularly-0.4.1.0-win-x64.msi
   certutil -hashfile .\Formularly-0.4.1.0-win-x64.msi SHA256
   ```

   Compare the printed value with the line for the file in `SHA256SUMS`.

   **macOS and Linux:**

   ```bash
   shasum -a 256 Formularly-0.4.1.0-mac-universal.dmg
   sha256sum -c SHA256SUMS
   ```

   The `sha256sum -c SHA256SUMS` command checks every file listed in the
   checksum file that is present in the current folder.

4. Install or run the file as described in [INSTALL.md](INSTALL.md):

   ```powershell
   # Windows
   msiexec /i Formularly-0.4.1.0-win-x64.msi
   ```

   ```bash
   # macOS
   hdiutil attach Formularly-0.4.1.0-mac-universal.dmg
   ditto /Volumes/Formularly/Formularly.app /Applications/Formularly.app

   # Linux
   sudo apt install ./Formularly-0.4.1.0-linux-x64.deb
   chmod +x Formularly-0.4.1.0-linux-x64.AppImage
   ./Formularly-0.4.1.0-linux-x64.AppImage
   ```

The checksum file and the detached signatures are the only extra files needed
for verification; the installer or disk image already contains everything the
application needs. The Windows MSI is built from the checkout with
`scripts\windows\build_installer.ps1` when a release artifact is not supplied,
and is signed only when a certificate is configured (no certificate is
included in the source tree).

## What needs no network

- **Installing and updating:** the installers, packages and disk images are
  self-contained. They do not download dependencies, run package managers or
  contact a server.
- **Running Formularly:** the editor, calculator, chemistry workspace,
  document commands (`export`, `convert`, `selftest`) and MCP tools run
  locally. The service listens on `127.0.0.1`; nothing is sent to the
  internet.
- **Word and PowerPoint add-ins:** the add-in pages and manifests are part of
  the installed application and are served from `https://localhost:8443` by
  the local service. The certificate is generated inside the application, so
  no external certificate tool is needed. Word/PowerPoint for the web also
  works offline from the browser's point of view once the manifests are
  uploaded, because the pane is loaded from `localhost`.
- **Browser:** the PWA caches the app shell after the first load from the
  local service and keeps working while the service runs.

## Building from source without a network

The Rust dependency sources are not committed to the repository. To build on
a computer without network access, prepare a vendor folder on a connected
computer with the same Rust toolchain and copy it across.

On the connected computer, from the repository root:

```bash
mkdir -p third_party/rust
cargo vendor third_party/rust > third_party/rust/config.toml
```

The generated `config.toml` redirects every crate in `Cargo.lock` to the
copied sources. Copy the whole repository together with `third_party/rust`,
then place `config.toml` at `.cargo/config.toml` inside the copied repository
and build offline:

```bash
mkdir -p .cargo
cp third_party/rust/config.toml .cargo/config.toml
cargo build --release --offline
./target/release/formularly --version
```

Prerequisites for a source build are a Rust stable toolchain, a C compiler and
libclang (the embedded JavaScript runtime binds against it); Node 20+ is
needed only to rebuild the JavaScript engine bundle or run the JavaScript
tests. The engine bundle `native/crates/formularly-js/src/engine_bundle.js`
is committed, so a clean checkout builds without Node. After changing files
under `app/js/core`, rebuild the bundle and copy it before going offline:

```bash
node scripts/build_js_bundle.mjs
node scripts/build_js_bundle.mjs --check
```

The bundler is the dependency-free script `scripts/build_js_bundle.mjs`, run
with Node alone (no npm packages). The JavaScript tests run with Node alone:

```bash
node --test tests/js/*.test.mjs
```

The Rust tests need the same vendored sources:

```bash
cargo test --workspace --offline
```

Release packages for the offline computer can be built on any machine with
the toolchain for that system: `scripts/windows/install.ps1` installs a source
checkout on Windows, `packaging/linux/build_deb.sh` and
`packaging/linux/build_appimage.sh` build the Linux packages, and the
application bundle for macOS is assembled from the release build of
`formularly`. The release workflow in `.github/workflows/release.yml` runs the
same builds on each operating system.

## Integrity and troubleshooting

| Symptom | Cause and fix |
|---|---|
| `SHA256` mismatch | The file was corrupted or altered in transit. Copy it again or download it again and verify against the signed `SHA256SUMS`. |
| `AppImages require FUSE to run` | Install FUSE 2 (`libfuse2` on Debian/Ubuntu), or run the AppImage with `--appimage-extract-and-run`. |
| Windows SmartScreen warning | The publisher is new. Choose **More info → Run anyway** after verifying the checksum. |
| macOS `cannot be opened because the developer cannot be verified` | Clear the quarantine flag with `xattr -dr com.apple.quarantine /Applications/Formularly.app` or right-click → **Open**. |
| `formularly: command not found` | Open a new terminal so `PATH` is reloaded, or run the binary from the install folder (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)). |
| `cargo` cannot find a crate with `--offline` | The vendor folder is missing or `.cargo/config.toml` does not point at it. Re-run `cargo vendor` on the connected computer and copy `third_party/rust` again. |
| `node scripts/build_js_bundle.mjs` says `engine bundle is out of date` | The committed bundle does not match `app/js/core`. Run the script without `--check` to rebuild it. |
| Add-in pane blank on the offline computer | Start `formularly serve --https --port 8443` and trust the local certificate (`formularly office cert trust`); see [TROUBLESHOOTING.md](TROUBLESHOOTING.md). |

## Files

| File | Purpose |
|---|---|
| `Cargo.toml`, `Cargo.lock` | Rust workspace and the pinned dependency versions used for vendoring. |
| `native/crates/` | Native crates: core, embedded JavaScript runtime, picture output, OOXML documents, OLE server, local service and the `formularly` command. |
| `native/crates/formularly-js/src/engine_bundle.js` | Committed bundle of `app/js/core` embedded in the native binary. |
| `scripts/build_js_bundle.mjs` | Rebuilds the engine bundle from `app/js/core` with Node alone and checks it (`--check`). |
| `app/`, `office/`, `data/` | Web application, Office add-in pages and data tables served by the local service. |
| `packaging/linux/` | Linux desktop integration, `.deb` and AppImage recipes. |
| `packaging/macos/`, `scripts/windows/` | macOS bundle build, registration and signing scripts; Windows icons, MSI generator, signing hook and script installer, verifier and uninstaller. |
| `scripts/office/` | Add-in certificate, sideload and diagnostic helpers. |
| `SHA256SUMS`, `SHA512SUMS` | Checksums published with each release. |
