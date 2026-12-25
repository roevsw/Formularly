# Release signing checklist

Use this checklist for every Formularly 0.4.1.0 release. Commands assume the
scripts from this directory are in `scripts/` and artifacts are collected in
`dist/release/`. Replace certificate names, key identifiers and version strings
with the values for the release being published.

## Before signing

- [ ] Version is `0.4.1.0` in `package.json`, `desktop/package.json`,
  `native/crates/formularly-core/src/lib.rs` (`PRODUCT_VERSION`), the Cargo
  manifests and the Office manifests,
  and the built artifact names contain `0.4.1.0`.
- [ ] Every artifact in `dist/release/` was built from the tagged source revision
  and has been smoke-tested on its target system.
- [ ] No development files are present: no `node_modules`, `__pycache__`,
  hidden folders, `.work` or editor backups. `formularly_release.py verify` flags
  unexpected files, and `checksums` lists exactly the files that should ship.
- [ ] Signing credentials are available only to the release operator:
  Windows code-signing certificate (thumbprint or PKCS#12 bundle), macOS
  Developer ID Application and Installer identities plus a `notarytool` keychain
  profile, OpenPGP secret key and/or minisign secret key.
- [ ] The public keys and certificate fingerprints that will be published match
  the private keys about to be used.

## Windows artifacts

- [ ] Sign the inner executables and DLLs first, then the installer:

  ```powershell
  .\scripts\windows\build_installer.ps1 -Sign -CertificateThumbprint <SHA-1 thumbprint>
  # or sign any collected executable/MSI with scripts\sign_windows.ps1:
  ```

  or, on Linux/macOS with `osslsigncode`:

  ```bash
  export FORMULARLY_SIGN_PFX_PASSWORD='...'
  ./scripts/sign_windows.sh --pfx certs/codesign.pfx --password-env FORMULARLY_SIGN_PFX_PASSWORD \
    dist/release/Formularly-0.4.1.0-win-x64.msi
  ```

- [ ] Each signed file reports `[signed]` and `[verified]`; `signtool verify /pa
  /v` or `osslsigncode verify` succeeds against a trusted root.
- [ ] Signature includes SHA-256 and an RFC 3161 timestamp (the default
  `http://timestamp.digicert.com`).
- [ ] Quick check on Windows:

  ```powershell
  Get-AuthenticodeSignature .\Formularly-0.4.1.0-win-x64.msi | Format-List Status, SignerCertificate
  ```

  Expected `Status : Valid`.

## macOS artifacts

- [ ] Sign the app bundle, DMG or package on a Mac with the Developer ID
  identities in the login keychain:

  ```bash
  ./scripts/sign_macos.sh --identity "$FORMULARLY_MACOS_IDENTITY" \
    --entitlements /path/entitlements.plist dist/Formularly.app

  ./scripts/sign_macos.sh --identity "$FORMULARLY_MACOS_IDENTITY" \
    --notarize --notary-profile "$FORMULARLY_NOTARY_PROFILE" dmg dist/Formularly.app

  ./scripts/sign_macos.sh --installer-identity "$FORMULARLY_MACOS_INSTALLER_IDENTITY" \
    --notarize --notary-profile "$FORMULARLY_NOTARY_PROFILE" pkg dist/Formularly-0.4.1.0-mac-universal.pkg
  ```

- [ ] `codesign --verify --deep --strict --verbose=2` succeeds.
- [ ] `spctl -a -vvv -t exec Formularly.app` and
  `spctl -a -vvv -t open --context context:primary-signature <dmg>` report
  `accepted`.
- [ ] `xcrun stapler validate` succeeds on every notarized app, DMG and package.
- [ ] If separate Apple Silicon and Intel builds are produced, both DMGs are
  signed and notarized independently; if a universal build is produced, the
  manifest reports `"arch": "universal"`.

## Checksums and detached signatures

- [ ] Generate checksums:

  ```bash
  python3 scripts/formularly_release.py checksums dist/release
  ```

  Expected output:

  ```
  SHA256SUMS: <n> file(s), sha256
  SHA512SUMS: <n> file(s), sha512
  ```

- [ ] Sign the checksum files:

  ```bash
  ./scripts/sign_checksums.sh --gpg-key "$GPG_KEY_ID" dist/release
  ```

  or, with minisign as well:

  ```bash
  ./scripts/sign_checksums.sh --gpg-key "$GPG_KEY_ID" --minisign-key keys/formularly.key dist/release
  ```

  On Windows:

  ```powershell
  .\scripts\sign_checksums.ps1 -Path dist\release -GpgKey <key id>
  ```

- [ ] `SHA256SUMS.asc` and/or `SHA256SUMS.minisig` exist beside both checksum
  files and verify with `gpg --verify` / `minisign -Vm`.

## Manifest

- [ ] Write the provenance manifest after all signing is complete:

  ```bash
  python3 scripts/formularly_release.py manifest dist/release \
    --product-version 0.4.1.0 --commit "$(git rev-parse HEAD)" \
    --source-url "https://example.invalid/formularly/releases/tag/v0.4.1.0"
  ```

  Expected output:

  ```
  RELEASE.json: <n> file(s), version 0.4.1.0
  ```

- [ ] Optionally sign the manifest:

  ```bash
  gpg --batch --armor --detach-sign --output dist/release/RELEASE.json.asc dist/release/RELEASE.json
  ```

- [ ] Confirm `RELEASE.json` lists every artifact with `sha256`, `sha512`,
  `kind`, `platform`/`arch` where applicable, and `inspection.signed` matching
  the signed state.

## Final verification

- [ ] Run the full verification from a clean copy of the release directory:

  ```bash
  python3 scripts/formularly_release.py verify dist/release \
    --require-signed --require-manifest \
    --minisign-pubkey keys/formularly.pub \
    --json dist/verification.json
  ```

  On Windows with a private test root, add
  `--osslsigncode <path> --ca-file certs\test\formularly-test-root.pem`; in
  normal releases `osslsigncode` or `signtool` checks the public chain.

- [ ] Output ends with `Result: OK` and the process exits `0`; every
  `signatures:coverage` check is `OK`, not a warning.
- [ ] `inspect` agrees for each platform binary:

  ```bash
  python3 scripts/formularly_release.py inspect dist/release/Formularly-0.4.1.0-win-x64.msi --require-signed
  python3 scripts/formularly_release.py inspect dist/release/Formularly.app --require-signed
  ```

- [ ] Repeat verification on a second machine with a fresh checkout and only the
  published public keys, to confirm nothing depends on local keys or state.
- [ ] Record the verification report alongside the release notes.

## Publishing

- [ ] Upload the artifacts, `SHA256SUMS`, `SHA512SUMS`, their `.asc`/`.minisig`
  signatures and `RELEASE.json` (and `RELEASE.json.asc` if produced) together.
- [ ] Publish the OpenPGP key fingerprint, minisign public key and Windows
  publisher certificate thumbprint in the release notes.
- [ ] Verify one downloaded artifact from the public URL on each operating
  system using the user commands in [SIGNING.md](SIGNING.md).
- [ ] Remove temporary signing material from the release workstation: exported
  PKCS#12 bundles, decrypted keys, test certificates and notarization passwords
  in shell history or CI logs.

## Rehearsal with test certificates

A complete rehearsal can be run without production credentials:

```bash
scripts/make_test_cert.sh certs/test-pki --password formularly-test
mkdir -p work
cp dist/release/Formularly-0.4.1.0-win-x64.msi work/unsigned.exe
scripts/sign_windows.sh --pfx certs/test-pki/formularly-test-codesign.pfx \
  --password formularly-test --no-timestamp --ca-file certs/test-pki/formularly-test-root.pem \
  work/unsigned.exe
python3 scripts/formularly_release.py inspect work/unsigned.exe
```

The inspected file must report `signed`, a matching `CN=Formularly Test Code
Signing` certificate and `digest matches`. Never publish anything signed with
the test PKI.
