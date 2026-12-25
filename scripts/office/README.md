# Office add-in setup helpers

Small, dependency-free helpers for the Word and PowerPoint add-ins. They run on
Windows, macOS and Linux; nothing here needs Microsoft Office installed.

| File | Purpose |
|---|---|
| `office_doctor.py` | Readiness check: validates both manifests, task panes and shared assets, starts the local server over HTTP or HTTPS, probes every manifest URL and export endpoint, inspects the development certificate and reports `formularly://` / `.eqe` registration. |
| `office_cert.py` | Creates the local HTTPS certificate (OpenSSL when available, built-in RSA/X.509 generator otherwise), verifies the key pair with a real TLS handshake, and adds/removes the certificate in the per-user trust store. |
| `sideload.ps1` | Windows: registers, removes or lists the two manifests in `HKCU\Software\Microsoft\Office\16.0\Wef\Developer` (the per-user developer sideload key) and can trust the certificate in one command. |
| `sideload.sh` | macOS: copies the manifests into the Word/PowerPoint `wef` folders. Linux/other: stages them for Word/PowerPoint for the web upload. |
| `office_check.ps1` | Windows wrapper that finds Python 3.10+ (`py` or `python`) and runs `office_doctor.py`. |
| `catalog.ps1` | Windows: registers a shared-folder catalog (`HKCU\Software\Microsoft\Office\16.0\WEF\TrustedCatalogs`) for a network share of manifests, optionally copying both manifests there. |

## Quick start

```bash
# any system: check the checkout and the local service
python scripts/office/office_doctor.py

# Windows (PowerShell)
py -3 scripts\office\office_cert.py ensure
py -3 scripts\office\office_cert.py trust
powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install
powershell -ExecutionPolicy Bypass -File scripts\office\office_check.ps1 -Https

# macOS
python3 scripts/office/office_cert.py ensure
python3 scripts/office/office_cert.py trust
sh scripts/office/sideload.sh install

# Linux (browser trust for Word/PowerPoint for the web; needs NSS certutil)
python3 scripts/office/office_cert.py ensure
python3 scripts/office/office_cert.py trust
```

Start the server with HTTPS on the port the manifests use:

```bash
python -m equation_editor serve --https --port 8443 --mcp-port 8765
```

`office_cert.py ensure` writes `localhost-cert.pem`, `localhost-key.pem` and
`localhost-cert.cer` into the per-user certificate folder the application uses:
`FORMULARLY_TLS_DIR` when set, otherwise `FORMULARLY_HOME/data/certificates`,
otherwise `%LOCALAPPDATA%\Formularly\certificates` on Windows,
`~/Library/Application Support/Formularly/certificates` on macOS or
`~/.local/share/formularly/certificates` on Linux. Pass `--dir DIR` to write
the files to another folder. Certificate details:

- self-signed development leaf certificate, RSA 2048, SHA-256, valid for
  397 days;
- `basicConstraints` critical `CA:FALSE` (not a certificate authority),
  `keyUsage` critical `digitalSignature,keyEncipherment` (no `keyCertSign` or
  `cRLSign`), `extendedKeyUsage` `serverAuth`;
- subject alternative names: `DNS:localhost`, `IP:127.0.0.1`, `IP:::1`;
- the OpenSSL backend writes a private configuration with a `[req]`
  `distinguished_name` entry (`prompt = no`) and a separate
  `[formularly_ext]` extensions block, passed with `-config` and
  `-extensions`; this works with OpenSSL 1.1.1 and 3.x and ignores extension
  settings in a global `openssl.cnf`;
- `office_cert.py` uses OpenSSL when it is available and falls back to its
  built-in generator (`--backend python` forces the built-in generator);
  `office_cert.mjs` uses Node's built-in generator by default (`--backend
  openssl` selects OpenSSL);
- the private key is written with private permissions where the system
  supports it;
- re-running `ensure` reuses a valid pair and replaces an expired, mismatched
  or differently profiled one.

Trust commands per system:

- **Windows:** `office_cert.py trust` calls `certutil -user -addstore Root` on
  the DER copy. Windows shows a security warning dialog; choose Yes. No
  administrator rights are required.
- **macOS:** `security add-trusted-cert -r trustRoot -k <login keychain>`. The
  login keychain password is requested by macOS.
- **Linux:** adds the certificate to the NSS database `~/.pki/nssdb` used by
  Chromium, Chrome and Edge (`certutil` from `libnss3-tools`). `--system` on
  `trust` copies it into the system anchor store when run as root.
  Firefox keeps its own store; import `localhost-cert.pem` from the certificate folder in
  Settings > Privacy & Security > Certificates.

## Exit codes

- `office_doctor.py`: 0 when no check failed (warnings allowed; `--strict`
  treats warnings as failures), 1 when a check failed or a version mismatched.
  `--json` prints `{ok, counts, checks[]}` for evidence.
- `office_cert.py`: 0 on success, 1 on failure, 2 when the platform trust tool
  is missing (`trust` on Linux without `certutil`).
- `sideload.sh` / `sideload.ps1`: `status` exits 1 when a manifest is not
  installed; `install` and `uninstall` exit 0 on success.

## Notes

- Manifest origin defaults to `https://localhost:8443`; use `--base-url` or
  `--port` for a different origin, and `--live https://localhost:8443` to probe
  a server that is already running.
- The manifests' `<Version>` is compared with `equation_editor/__init__.py`
  (`__version__`), so a version bump that misses a manifest fails the check.
- `sideload.ps1` changes only `HKEY_CURRENT_USER`. Word and PowerPoint must be
  restarted after install/uninstall. The manifests are the same files the
  task panes are served from, so no copy step is needed.
- The full per-system test plan for real Word and PowerPoint is
  `docs/TEST-PLAN-WORD-POWERPOINT.md`; the checks for these helpers are in
  `tests/test_office_tooling.py`.
