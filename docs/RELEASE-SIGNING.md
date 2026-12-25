# Release signing and provenance for Formularly 0.4.1.0

This directory contains the signing, checksum and provenance tooling for Formularly
releases. It covers the Windows executables and installers, the macOS app bundle,
DMG and package, the Linux and source archives, Office add-in
packages and the local test certificates used while rehearsing a release.

The Python verifier uses only the standard library and runs on Windows, macOS and
Linux. The shell and PowerShell wrappers call the signing tools that are standard
on each platform (`signtool`, `codesign`, `notarytool`, `stapler`, `gpg`,
`minisign`, `osslsigncode`). Nothing here needs a Python package beyond Python
3.10 or newer.

## Contents

| File | Purpose |
| --- | --- |
| `scripts/formularly_release.py` | Checksums (`SHA256SUMS`, `SHA512SUMS`), `RELEASE.json` manifest, embedded signature inspection (PE Authenticode and Mach-O), release verification |
| `scripts/sign_windows.ps1` | Authenticode signing with `signtool` on Windows (PFX bundle or certificate thumbprint) |
| `scripts/sign_windows.sh` | Cross-platform Authenticode signing with `osslsigncode` on Linux and macOS |
| `scripts/sign_macos.sh` | Nested `codesign`, DMG creation and signing, `productsign`, notarization, stapling and verification |
| `scripts/sign_checksums.sh` | OpenPGP and minisign signing/verification of checksum files on Linux and macOS |
| `scripts/sign_checksums.ps1` | OpenPGP and minisign signing/verification of checksum files on Windows |
| `scripts/make_test_cert.sh` | Test root CA and code-signing certificate for OpenSSL-capable systems |
| `scripts/make_test_cert.ps1` | Test code-signing certificate for the current user's Windows certificate store |
| `SIGNING.md` | Platform signing reference: keys, timestamps, notarization, verification, limits |
| `RELEASE-CHECKLIST.md` | Ordered release signing and verification checklist |
| `RELEASE-MANIFEST.md` | `RELEASE.json` schema and fields |
| `tests/` | Automated tests for the tool and every wrapper script |

## Release flow

Collect the built artifacts in one directory, for example `dist/release/`:

```
Formularly-0.4.1.0-win-x64.msi
Formularly-0.4.1.0-linux-x64.AppImage
Formularly-0.4.1.0-linux-x64.deb
Formularly-0.4.1.0-mac-arm64.dmg
Formularly-0.4.1.0-mac-x64.dmg
formularly-0.4.1.0-source.tar.gz
formularly-0.4.1.0-py3-none-any.whl
formularly-office-addins.zip
formularly-word-addin.zip
formularly-powerpoint-addin.zip
formularly-libreoffice.oxt
```

Then sign and index the directory in this order:

1. **Sign executables and bundles on their own platforms.**
   - Windows: `scripts/sign_windows.ps1 -Path dist\release -Recurse -Thumbprint <SHA-1 thumbprint>`
     (or `-PfxPath certs\codesign.pfx` with `FORMULARLY_SIGN_PFX_PASSWORD` set).
   - Linux/macOS cross-signing: `scripts/sign_windows.sh --pfx certs/codesign.pfx --password-env FORMULARLY_SIGN_PFX_PASSWORD dist/release/Formularly-0.4.1.0-win-x64.msi`.
   - macOS: `scripts/sign_macos.sh --identity "$FORMULARLY_MACOS_IDENTITY" --notarize --notary-profile "$FORMULARLY_NOTARY_PROFILE" dmg Formularly.app`, or `pkg` for a `.pkg`, or `app` for a zipped app bundle.
2. **Write checksums.**
   `python3 scripts/formularly_release.py checksums dist/release`
3. **Sign the checksum files.**
   - Linux/macOS: `scripts/sign_checksums.sh --gpg-key "$GPG_KEY_ID" dist/release`
     (add `--minisign-key keys/formularly.key` to write `.minisig` files as well).
   - Windows: `scripts/sign_checksums.ps1 -Path dist\release -GpgKey <key id> -Generate`
4. **Write the provenance manifest.**
   `python3 scripts/formularly_release.py manifest dist/release --product-version 0.4.1.0 --commit "$(git rev-parse HEAD)"`
5. **Optionally sign the manifest.**
   `gpg --batch --armor --detach-sign --output dist/release/RELEASE.json.asc dist/release/RELEASE.json`
6. **Verify the whole directory.**
   `python3 scripts/formularly_release.py verify dist/release --require-signed --require-manifest --json dist/verification.json`

`verify` exits `0` when every check passes, `1` when any check fails and `2` on a
usage or input error. It is safe to run on any operating system: checksum and
manifest checks always run, embedded PE and Mach-O signatures are inspected by
the Python code itself, and `gpg`, `minisign`, `osslsigncode` or `codesign` are
used for full trust-chain checks when they are available.

## What "signed" means

The verifier recognises three ways a release file can be covered:

- **Embedded** - a PE file carries a valid Authenticode signature whose
  Authenticode digest matches the file bytes, or a Mach-O file carries an
  `LC_CODE_SIGNATURE` load command with a valid embedded signature superblob.
  When `osslsigncode` or `codesign` is installed, the trust chain is checked too.
- **Detached** - a `<file>.asc`, `<file>.sig` or `<file>.minisig` signature
  verifies against the file.
- **Signed checksums** - the file is listed in `SHA256SUMS` or `SHA512SUMS`, that
  checksum file verifies, and the checksum file itself carries a valid OpenPGP or
  minisign signature.

`--require-signed` fails when any release file has none of the three. Archives,
wheels, AppImage, `.deb`, `.oxt` and source tarballs are normally covered through
the signed checksum file; Windows PE files and macOS bundles also carry embedded
signatures.

## Integrating with the project

Copy `scripts/*` into the project's `scripts/` directory and `tests/*` into its
`tests/` directory. The Python tool and all wrapper scripts use paths relative to
their own location and have no other assumptions about the source tree:

- `formularly_release.py` takes the release directory as its positional argument.
- `sign_windows.ps1`, `sign_windows.sh`, `sign_macos.sh` and the checksum signing
  scripts take artifact paths or directories and can be called from any working
  directory.
- Tool locations can be overridden with `FORMULARLY_OSSLSIGNCODE`,
  `FORMULARLY_GPG`, `FORMULARLY_MINISIGN`, or the `--osslsigncode`, `--gpg`,
  `--minisign` and `--signtool` options.

The release directory can also be nested; file names in `SHA256SUMS` and
`RELEASE.json` use forward slashes. Checksum files, `RELEASE.json` and files
ending in `.asc`, `.sig` or `.minisig` are treated as release metadata and are
not listed as artifacts. Temporary files and operating-system droppings such as
`.DS_Store` and `Thumbs.db` are ignored.

In a CI pipeline, run each platform signing wrapper in the job that has the
matching credentials: `sign_windows.ps1` on the Windows runner, `sign_macos.sh`
on the macOS runners and `sign_windows.sh`/`sign_checksums.sh` on Linux. Upload
the signed files into one release directory, then run `checksums`,
`sign_checksums` and `manifest` in a final job (or on the release workstation)
and gate publication on `verify --require-signed --require-manifest`. Passwords
and identities come from environment variables
(`FORMULARLY_SIGN_PFX_PASSWORD`, `FORMULARLY_MACOS_IDENTITY`,
`FORMULARLY_MACOS_INSTALLER_IDENTITY`, `FORMULARLY_NOTARY_PROFILE`) so no secret
needs to appear in a command line.

## Testing

```bash
cd scripts
python3 -m unittest discover -s tests -v
```

The suite exercises the Python tool directly and through its command line, the
real PE and Mach-O parsers, checksum and manifest tamper detection, and every
shell and PowerShell wrapper. Optional tools are detected through `PATH`:

| Tool | Tests enabled |
| --- | --- |
| `bash` | Shell wrapper execution and `bash -n` syntax checks |
| `shellcheck` | Static analysis of the shell wrappers |
| `openssl` | Test certificate generation and PFX verification |
| `gpg` | OpenPGP signing, verification and tamper tests |
| `minisign` | minisign signing, verification and tamper tests |
| `osslsigncode` | Real Authenticode signing of a generated PE image and digest checks |
| `pwsh` (PowerShell 7) | PowerShell parser checks and script runs against mock `signtool` |

A run with all of the above available reports 74 tests passed. A run with only
Python, `bash`, `openssl` and `gpg` reports 74 tests with 23 skipped; each
skipped class names the missing tool in its skip message. Tests create their own
temporary directories and remove them afterwards.

## Test certificates

`scripts/make_test_cert.sh` and `scripts/make_test_cert.ps1` create throwaway
code-signing certificates for local rehearsals. They must never be used for a
published release. The shell script writes a two-tier test PKI (root CA and
code-signing leaf) with a PKCS#12 bundle usable by both `osslsigncode` and
`signtool`; the PowerShell script creates a self-signed code-signing certificate
in the current user's store and can trust it locally with `-Trust`.

## Documentation

- [docs/SIGNING.md](SIGNING.md) - platform signing reference, key handling,
  timestamping, notarization, verification commands and security limits.
- [docs/RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md) - the ordered checklist
  to follow for a release, including exact commands and the expected results.
- [docs/RELEASE-MANIFEST.md](RELEASE-MANIFEST.md) - the `RELEASE.json` schema.
