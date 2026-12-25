# Signing and verification

This document describes how Formularly 0.4.1.0 release files are signed on
each platform, how the signatures and checksums are verified, and how to handle
keys and certificates safely. The commands assume the release files are in
`dist/release/` and that the repository's `scripts/` folder is on hand.

## Trust model

A published release consists of the artifact files, `SHA256SUMS` and
`SHA512SUMS`, their detached signatures (`*.asc` and/or `*.minisig`), and
`RELEASE.json`. Three independent mechanisms protect it:

1. **Authenticode** on Windows PE files and **code signing + notarization** on
   macOS bundles and disk images, verified by the operating system.
2. **Detached signatures** (OpenPGP and/or minisign) over the checksum files and,
   optionally, over individual artifacts and `RELEASE.json`.
3. **Checksums** tying every artifact to the signed checksum files, and a
   provenance manifest recording size, SHA-256, SHA-512, file kind, target
   platform and embedded signature state.

A consumer can verify at whatever level their tools allow: `sha256sum -c` alone,
checksum verification plus `gpg --verify`, `Get-AuthenticodeSignature` on
Windows, `codesign`/`spctl` on macOS, or the full bundle with the release
verifier (`scripts/formularly_release.py verify`).

Release files built by `.github/workflows/release.yml` are, per system:

| System | Files |
|---|---|
| Windows | `Formularly-0.4.1.0-win-x64.msi`, `Formularly-0.4.1.0-win-x64.zip` |
| macOS | `Formularly-0.4.1.0-mac-universal.dmg`, `Formularly-0.4.1.0-mac-universal.zip` |
| Linux | `Formularly-0.4.1.0-linux-x64.AppImage`, `Formularly-0.4.1.0-linux-x64.deb` |
| Source | `Formularly-0.4.1.0-source.zip` |
| Add-ins | `formularly-word-addin.zip`, `formularly-powerpoint-addin.zip`, `formularly-office-addins.zip`, `formularly-libreoffice.oxt` |

## Windows Authenticode

### What to sign

Sign the Windows MSI (and the portable executable or launcher) and the
application executable and DLLs it ships. Sign from the inside out: sign bundled
binaries first, then the MSI that wraps them. `scripts/windows/build_installer.ps1 -Sign` signs the executables supplied with `-Binary`/`-DesktopBinary` and then the MSI, and `scripts/windows/sign_installer.ps1` verifies every signature with `signtool verify /pa /v`; `-SignBinaries` is implied and kept for compatibility. No certificate is included in the repository, and an unsigned MSI is never labelled signed. A `-DryRun` plan never signs and never requires a certificate; a signing test on a real Windows host may create a temporary test certificate outside the repository and must remove it afterwards. A `.zip` archive cannot carry
an Authenticode signature; sign the executable inside it and cover the archive
with the signed checksum files.

### Credentials

Two credential arrangements are supported by `scripts/sign_windows.ps1`:

- **Certificate thumbprint** (preferred for repeatable builds): import the
  code-signing certificate once into the current user's personal store and pass
  its SHA-1 thumbprint. The private key stays in the certificate store or a
  hardware token and is never written to the command line:

  ```powershell
  Import-PfxCertificate -FilePath certs\codesign.pfx -CertStoreLocation Cert:\CurrentUser\My -Password (Read-Host -AsSecureString)
  .\scripts\sign_windows.ps1 -Path dist\release -Recurse -Thumbprint 0123456789ABCDEF0123456789ABCDEF01234567
  ```

- **PKCS#12 bundle**: pass `-PfxPath` and either `-PfxPassword` or, better, set
  the password in `FORMULARLY_SIGN_PFX_PASSWORD` so it does not appear in shell
  history. The script never prints the password.

If `-Signtool` is omitted the script looks for `signtool.exe` on `PATH` and then
in the Windows Kits 10 `bin` directories, newest version first. Install the
Windows SDK if no signing tool is present.

### Command line produced

The script runs `signtool.exe` with:

```
sign /fd sha256 /tr <timestamp-url> /td sha256 /d "Formularly" /du <url> /sha1 <thumbprint> <file>
```

or `/f <pfx> /p <password>` instead of `/sha1 <thumbprint>`. The default
timestamp authority is `http://timestamp.digicert.com`; any RFC 3161 authority
can be supplied with `-TimestampUrl`. Pass `-SkipTimestamp` only for offline
tests. Timestamps keep signatures verifiable after the certificate expires and
are strongly recommended for published releases.

### Cross-signing from Linux or macOS

`scripts/sign_windows.sh` performs the same Authenticode signing with
`osslsigncode`, which is useful when the release is assembled on Linux or macOS:

```bash
export FORMULARLY_SIGN_PFX_PASSWORD='...'
./scripts/sign_windows.sh --pfx certs/codesign.pfx --password-env FORMULARLY_SIGN_PFX_PASSWORD \
  --timestamp http://timestamp.digicert.com --desc Formularly \
  dist/release/Formularly-0.4.1.0-win-x64.msi
```

It accepts either a PKCS#12 bundle (`--pfx`) or PEM files (`--cert`, `--key`),
signs in place through a temporary directory, and verifies the result with
`osslsigncode verify` unless `--no-verify` is given. `--verify-only` checks
existing signatures. If a private CA (for example the test PKI) signed the
binary, pass `--ca-file root.pem` when verifying.

### Local test certificate

On Windows, `scripts/make_test_cert.ps1 -OutDir certs\test -Trust` creates a
self-signed code-signing certificate for the current user, exports it as
`formularly-test-codesign.pfx`/`.cer`/`.pem`, and adds it to the current user's
Trusted Root and Trusted Publisher stores so `signtool verify /pa` and
`Get-AuthenticodeSignature` accept test signatures. `-Uninstall` removes the
certificate from those stores.

On Linux and macOS, `scripts/make_test_cert.sh certs/test --password secret`
creates a two-tier test PKI (root CA plus code-signing leaf) and writes a
PKCS#12 bundle, PEM files and a DER certificate. The PKCS#12 export uses the
legacy provider when available for compatibility with older signing tools.

Test certificates are for local rehearsals only. Never ship anything signed with
them.

### Verifying on Windows

```powershell
Get-AuthenticodeSignature .\Formularly-0.4.1.0-win-x64.msi | Format-List Status, StatusMessage, SignerCertificate
signtool verify /pa /v .\Formularly-0.4.1.0-win-x64.msi
Get-FileHash -Algorithm SHA256 .\Formularly-0.4.1.0-win-x64.msi
```

`Status` should be `Valid` and the signer certificate should match the published
publisher. EV certificates improve SmartScreen reputation immediately; OV
certificates build reputation over time.

## macOS code signing and notarization

`packaging/macos/sign.sh`, `notarize.sh`, `staple.sh` and `verify.sh` drive
`codesign`, `xcrun notarytool`, `xcrun stapler`, `spctl` and `ditto`. They must
run on macOS; every script accepts `--dry-run` to print the commands on any
system, and real signing needs the Xcode command line tools installed.

The macOS build produces a universal `Formularly.app` (Apple Silicon and
Intel) with `packaging/macos/build_app.sh --arch universal`; the same command
with `--zip` and `--dmg` writes `dist/macos/Formularly-<version>-mac-<arch>.zip`
and `.dmg`, and `lipo -archs Formularly.app/Contents/MacOS/formularly-bin`
confirms both architectures are present.

### Identities and notarization credentials

- Signing identity: `Developer ID Application: Example Name (ABCDE12345)`,
  passed with `--identity` or `FORMULARLY_MACOS_IDENTITY`. List the identities
  available on the Mac with `security find-identity -v -p codesigning`.
- Notarization credentials: store a `notarytool` keychain profile once with
  `xcrun notarytool store-credentials formularly-notary` (Apple ID, developer
  identifier and an app-specific password) and use `--profile formularly-notary`
  or `FORMULARLY_NOTARY_PROFILE`. An App Store Connect API key works as an
  alternative: `--key`, `--key-id` and `--issuer` (or `FORMULARLY_NOTARY_KEY_PATH`,
  `FORMULARLY_NOTARY_KEY_ID` and `FORMULARLY_NOTARY_ISSUER`). Keep the `.p8`
  key outside the project and readable only by the build account.

### Signing the bundle

```bash
export FORMULARLY_MACOS_IDENTITY="Developer ID Application: Example Name (ABCDE12345)"
packaging/macos/sign.sh Formularly.app
packaging/macos/sign.sh --identity "$FORMULARLY_MACOS_IDENTITY" \
    --entitlements /path/entitlements.plist Formularly.app
packaging/macos/sign.sh --dry-run --identity "$FORMULARLY_MACOS_IDENTITY" Formularly.app
```

The script signs nested libraries, frameworks, helper applications and Mach-O
executables inside `Contents/MacOS` first, then the bundle itself with the
hardened runtime (`--options runtime`) and a secure timestamp. `--no-timestamp`
is for local testing, `--no-verify` skips the post-signing check, and
`--assess` adds the `spctl` Gatekeeper assessment. Inspect the result with:

```bash
codesign -dv --verbose=4 Formularly.app
codesign --verify --deep --strict --verbose=2 Formularly.app
```

### Notarize, staple and verify

```bash
packaging/macos/notarize.sh Formularly.app
packaging/macos/notarize.sh --profile "$FORMULARLY_NOTARY_PROFILE" Formularly.app
packaging/macos/notarize.sh --key "$FORMULARLY_NOTARY_KEY_PATH" \
    --key-id "$FORMULARLY_NOTARY_KEY_ID" --issuer "$FORMULARLY_NOTARY_ISSUER" \
    Formularly-0.4.1.0-mac-universal.dmg
packaging/macos/staple.sh Formularly.app
packaging/macos/verify.sh --stapled Formularly.app
packaging/macos/verify.sh --stapled Formularly-0.4.1.0-mac-universal.dmg
```

`notarize.sh` wraps an application bundle in a temporary zip with `ditto` for
submission, submits `.dmg` and `.pkg` files directly, waits for the result and
then runs `staple.sh` unless `--no-staple` is given. Zip archives cannot be
stapled; staple the `.app`, `.dmg` or `.pkg`. `staple.sh` runs
`xcrun stapler staple` followed by `xcrun stapler validate` (`--verify` only
validates). `verify.sh` runs `codesign --verify --deep --strict` and
`spctl -a -vvv -t exec` for a bundle, `codesign --verify` and `spctl -t open`
for a disk image, and `pkgutil --check-signature` for an installer; with
`--stapled` it also runs `xcrun stapler validate`.

### Universal binaries

A universal Mach-O carries the Apple Silicon and Intel code in one file;
`codesign` signs the whole binary and the provenance manifest records
`"arch": "universal"` with the architecture list. The release inspector
(`scripts/formularly_release.py inspect`) parses both thin and universal Mach-O
headers and reports whether every slice carries an `LC_CODE_SIGNATURE` command
with a valid `CSMAGIC_EMBEDDED_SIGNATURE` superblob.

An unsigned local development build downloaded from another machine carries the
quarantine attribute; `xattr -dr com.apple.quarantine Formularly.app` clears it
for local testing only. Published builds must be signed and notarized so
Gatekeeper accepts them without that extra manual action. `packaging/macos/register.sh
--app /Applications/Formularly.app` re-registers the bundle with LaunchServices
after it is copied or moved.

## Linux and detached signatures

Linux packages (`.AppImage`, `.deb`), source archives and Office add-in bundles
are protected by detached signatures over the checksum files:

```bash
./scripts/sign_checksums.sh --gpg-key <key id> dist/release
./scripts/sign_checksums.sh --gpg-key <key id> --minisign-key keys/formularly.key dist/release
```

This writes `SHA256SUMS.asc`/`SHA512SUMS.asc` (armored OpenPGP detached
signatures) and/or `.minisig` files. Signing individual files is also supported
by the verifier: a signature named `<file>.asc`, `<file>.sig` or `<file>.minisig`
next to an artifact is checked and satisfies `--require-signed` for that file.

A `minisign` key pair can be generated with
`minisign -G -p formularly.pub -s formularly.key`; keep the secret key offline
or in a protected CI secret and publish the public key on the download page.
For OpenPGP, publishing the signing key fingerprint (and the key itself on a
keyserver) lets users confirm the signature:

```bash
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS
minisign -Vm SHA256SUMS -p formularly.pub
```

Checksum files use the GNU coreutils format (`<hex digest>  <relative name>`,
LF line endings, UTF-8). File names must not contain backslashes, newlines or
`..` components; the verifier rejects such entries instead of guessing.

## Provenance manifest

`./scripts/formularly_release.py manifest dist/release` writes `RELEASE.json`,
described in [RELEASE-MANIFEST.md](RELEASE-MANIFEST.md). It records:

- product name and version (`0.4.1.0` by default, or `--product-version`),
- creation time (UTC; `SOURCE_DATE_EPOCH` makes it deterministic),
- optional source information (`--commit`, `--source-url`, `--notes`),
- each release file with size, SHA-256, SHA-512, inferred kind, platform and
  architecture, embedded signature inspection and detached signature files,
- checksum files with their hashes and signatures.

The manifest is generated after signing so that the recorded signature state
matches the published files. Verification compares sizes, hashes and recorded
signature state, so replacing a signed binary with an unsigned one is detected
even if the checksum file were regenerated.

The manifest is a provenance index, not a signature by itself. If its metadata
needs authentication, sign it as well (`gpg --armor --detach-sign --output
RELEASE.json.asc RELEASE.json`); `verify` checks a `RELEASE.json.asc` or
`RELEASE.json.minisig` when present.

## Verifier commands

`scripts/formularly_release.py` is the release helper that writes checksums and
`RELEASE.json` and verifies a release folder. It is a repository build tool
that runs on the release computer and uses the Python 3 interpreter available
there; it is not part of the installed application, which contains no Python.

```
./scripts/formularly_release.py checksums DIR [--algorithm sha256|sha512|all] [--exclude GLOB ...]
./scripts/formularly_release.py manifest DIR [--product-version 0.4.1.0] [--commit SHA] [--source-url URL] [--created ISO]
./scripts/formularly_release.py verify DIR [--require-signed] [--require-manifest] [--checksums-only]
        [--allow-extra] [--gpg PATH] [--gpg-homedir DIR] [--minisign PATH] [--minisign-pubkey FILE]
        [--osslsigncode PATH] [--ca-file FILE] [--json REPORT] [--quiet]
./scripts/formularly_release.py inspect FILE [--json] [--require-signed]
```

`verify` checks:

- `checksums:SHA256SUMS` / `checksums:SHA512SUMS` — every listed file matches,
  every release file is listed (unless `--allow-extra`), no malformed lines.
- `signature:<file>:<sig>` — detached OpenPGP or minisign verification result.
- `authenticode:<file>` — `osslsigncode verify` trust chain result for signed PE
  files when `osslsigncode` is available; `--ca-file` supplies a private root for
  test certificates.
- `codesign:<file>` — `codesign --verify --deep --strict` on macOS.
- `signatures:coverage` — passes with `--require-signed` when every release file
  is embedded-signed, detached-signed or covered by signed checksums; otherwise
  records unsigned files as a warning.
- `manifest:RELEASE.json` — manifest matches the directory.

Exit codes: `0` success, `1` verification failure, `2` usage or input error.

Embedded inspection details:

- **PE**: parses the DOS, COFF and optional headers, reads the certificate table
  entry, walks `WIN_CERTIFICATE` entries, decodes PKCS#7 `SignedData` and
  `SpcIndirectDataContent`, extracts X.509 subject/issuer/serial/validity and
  SHA-256 fingerprint, and recomputes the Authenticode file digest (skipping the
  checksum field, the certificate table entry and the certificate table). A
  tampered byte in a signed image makes `digest_ok` false. Trust-chain
  validation is delegated to `osslsigncode` or the operating system.
- **Mach-O**: parses thin and universal headers, walks load commands, and checks
  that each slice has an `LC_CODE_SIGNATURE` command pointing at an embedded
  signature superblob (`0xfade0cc0`) inside the file.
- **Other formats**: identified by magic bytes (zip, gzip, xz, zstd, bzip2, ar,
  xar, dmg, ole, tar, elf) for the manifest; no embedded signature is assumed.

## Key handling

- Never commit private keys, PKCS#12 bundles, minisign secret keys or OpenPGP
  secret key material to the repository. Pass paths through environment variables
  or CI secrets and delete temporary key files after use.
- Prefer hardware-backed keys or a certificate store thumbprint for Windows
  signing; use a dedicated CI service account with access only to the signing
  key.
- Keep the OpenPGP or minisign signing key offline or in a managed secret store;
  sign only the checksum files, which are small, and publish the public key
  fingerprint in release notes.
- Timestamp every Windows and macOS signature. Do not use SHA-1 for new
  Authenticode signatures; the scripts request SHA-256 and an RFC 3161 timestamp.
- Rotate credentials if a key is exposed and publish a new release rather than
  re-signing under the same version with a different key.

## Limits

- Trust-chain verification for Windows files needs `osslsigncode` on Linux/macOS
  or `signtool`/`Get-AuthenticodeSignature` on Windows; the inspection alone
  verifies structure and file digest integrity.
- The release helper parses PE and Mach-O executables directly. `.msi`
  containers, `.dmg` images and `.pkg` archives are covered through signed
  checksum files; their signatures are checked with `signtool`, `pkgutil`,
  `spctl` and `stapler` on their native systems as listed in the checklist.
- Notarization and Gatekeeper assessment require macOS and Apple credentials;
  `--dry-run` validates command construction elsewhere.
- Revocation checking follows the defaults of the invoked signing tool
  (`osslsigncode verify` can be given `-CRLfile` separately if a CRL is
  published).
- The scripts do not manage key generation for production certificates; use the
  certificate authority's process and import the issued certificate.
