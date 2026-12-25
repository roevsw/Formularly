# Storage locations

Formularly 0.4.1.0 separates the program from the files it changes while
running. The
installation folder can be read-only — `Program Files`, `/Applications`, a
system package prefix or a read-only container image — because every writable
file belongs to the user's profile. The native application selects these
locations at start-up from the platform conventions and the environment
variables below.

## Per-user directories

| Purpose | Windows | macOS | Linux and other freedesktop systems |
|---|---|---|---|
| Configuration | `%APPDATA%\Formularly` | `~/Library/Application Support/Formularly` | `$XDG_CONFIG_HOME/formularly` (`~/.config/formularly`) |
| Data | `%LOCALAPPDATA%\Formularly` | `~/Library/Application Support/Formularly` | `$XDG_DATA_HOME/formularly` (`~/.local/share/formularly`) |
| Equation library | `%LOCALAPPDATA%\Formularly\library` | `~/Library/Application Support/Formularly/library` | `$XDG_DATA_HOME/formularly/library` (`~/.local/share/formularly/library`) |
| Cache | `%LOCALAPPDATA%\Formularly\Cache` | `~/Library/Caches/Formularly` | `$XDG_CACHE_HOME/formularly` (`~/.cache/formularly`) |
| Logs | `%LOCALAPPDATA%\Formularly\Logs` | `~/Library/Logs/Formularly` | `$XDG_STATE_HOME/formularly` (`~/.local/state/formularly`) |
| Temporary files | `%TEMP%\Formularly` | `$TMPDIR/formularly` | `$TMPDIR/formularly` (usually `/tmp/formularly`) |
| HTTPS certificate | `%LOCALAPPDATA%\Formularly\certificates` | `~/Library/Application Support/Formularly/certificates` | `~/.local/share/formularly/certificates` |

Relative `XDG_*` values are ignored, as the XDG base directory convention
requires; the `~` fallbacks above are used instead. When `APPDATA`,
`LOCALAPPDATA`, `TEMP` or `TMPDIR` is unset, the platform's usual profile
subdirectory is used. The XDG variables apply on Linux only; on Windows and
macOS the platform folders above are always used.

Directories are created only when something writes to them. Newly created
directories are restricted to the current user (`0700`) on POSIX systems, and
the private key is written with mode `0600`.

The equation library (equations, revisions, leases and the preview cache)
lives in `library/` inside the data folder, or in the folder named by
`FORMULARLY_LIBRARY_DIR`.

## Redirecting the locations

| Variable | Effect |
|---|---|
| `FORMULARLY_HOME` | One base folder for everything: `config/`, `data/`, `cache/`, `logs/` and `tmp/` beneath it, with certificates in `certificates/` under `data/` |
| `FORMULARLY_CONFIG_DIR` | Configuration folder |
| `FORMULARLY_DATA_DIR` | Data folder; the certificate folder follows it unless `FORMULARLY_TLS_DIR` is set |
| `FORMULARLY_CACHE_DIR` | Cache folder |
| `FORMULARLY_LOG_DIR` | Log folder |
| `FORMULARLY_TEMP_DIR` | Temporary folder |
| `FORMULARLY_TLS_DIR` | Certificate and key folder |
| `FORMULARLY_LIBRARY_DIR` | Equation library folder instead of `library/` under the data folder |
| `FORMULARLY_TLS_CERT`, `FORMULARLY_TLS_KEY` | An existing PEM certificate and key to use instead of the generated pair; set both together |

Individual variables win over `FORMULARLY_HOME`. Empty or whitespace-only
values are treated as unset, and a leading `~` expands to the user's home
folder. Absolute paths are recommended so the setting does not depend on the
working directory.

```powershell
# Windows PowerShell
$env:FORMULARLY_HOME = 'D:\FormularlyState'
formularly serve --https --port 8443
```

```bash
# macOS and Linux
export FORMULARLY_HOME="$HOME/FormularlyState"
formularly serve --https --port 8443
```

A portable copy on a USB drive or a shared network folder can use the same
mechanism by pointing `FORMULARLY_HOME` at that folder.

## HTTPS certificate

`formularly serve --https --port 8443` keeps the local development certificate
in the per-user certificate folder shown above:

- `localhost-cert.pem` — the public CA:FALSE leaf certificate for `localhost`,
  `127.0.0.1` and `::1` (`basicConstraints` critical CA:FALSE, `keyUsage`
  critical `digitalSignature,keyEncipherment`, `extendedKeyUsage`
  `serverAuth`);
- `localhost-key.pem` — the private key (mode `0600` on POSIX).

On the first HTTPS start the pair is generated inside the application and
written into place; no external `openssl` program is involved. A non-quiet
start prints the certificate path (`Certificate: …`). Later starts reuse the
pair; an unreadable or mismatched pair is regenerated so a crashed generation
cannot block startup. `formularly office cert ensure` creates the same pair on
request (`--force` replaces an existing one).

To use your own certificate (for example one created by `mkcert localhost
127.0.0.1`), set both variables to the PEM files:

```bash
export FORMULARLY_TLS_CERT="$HOME/certs/localhost.pem"
export FORMULARLY_TLS_KEY="$HOME/certs/localhost-key.pem"
formularly serve --https --port 8443
```

The files are checked at startup: a missing file, one variable without the
other, or a certificate and key that do not match produces a message naming
the file or variable to fix. Trusting the certificate is done in the operating
system or browser certificate store; the path printed at startup is the file
to import, and `formularly office cert trust` performs the trust operation for
the current user.

## Read-only installations

The application and the command line never write into the application folder:

- `formularly selftest` and `formularly serve` (HTTP and HTTPS) run from a
  read-only copy, including paths containing spaces or non-ASCII characters;
- the HTTPS certificate goes to the per-user certificate folder, or to the
  folder named by `FORMULARLY_TLS_DIR` / `FORMULARLY_HOME`;
- when no writable location is available and no certificate pair is supplied,
  startup stops with an error that names the directory and the variable to set.

If a writable folder cannot be created, point `FORMULARLY_HOME` (or
`FORMULARLY_TLS_DIR` for certificates only) at a folder the user can write
to, or supply `FORMULARLY_TLS_CERT` and `FORMULARLY_TLS_KEY`.

## Removing user data

The application folder can be deleted at any time. To remove the settings,
caches, logs, certificates and temporary files as well, delete the per-user
folders listed in the table above (or the single folder named by
`FORMULARLY_HOME`):

- **Windows:** `%APPDATA%\Formularly` and `%LOCALAPPDATA%\Formularly`. The
  Windows uninstaller handles Formularly's local data folders
  (`%LOCALAPPDATA%\Formularly\ole`, `runtime` and `certificates`): it asks
  whether to remove them in an interactive console (only the explicit "No"
  removes them), removes them without asking with `-Silent` or `-RemoveData`
  (alias `-Purge`), and keeps them with `-KeepData`. The MSI deferred,
  impersonated DLL custom action removes the three folders after `RemoveFiles`
  in the execution script with retries, verifies that each is gone, removes
  the parent only when empty and reports failures in plain words; other files
  in the data folder are left in place and linked or junction folders are
  refused. The MSI closes a running Formularly before it removes anything; the
  script uninstaller does not, so close Formularly before running it, because
  a running instance creates `runtime` (and `ole` for an equation) again.
  Remove the development certificate from the Windows certificate store
  separately if it was trusted there (`certutil.exe -user -delstore Root localhost`).
- **macOS:** `~/Library/Application Support/Formularly`,
  `~/Library/Caches/Formularly` and `~/Library/Logs/Formularly`. Remove the
  development certificate from Keychain Access separately if it was trusted
  there (`security delete-certificate -c localhost ~/Library/Keychains/login.keychain-db`).
- **Linux:** `~/.config/formularly`, `~/.local/share/formularly`,
  `~/.cache/formularly` and `~/.local/state/formularly`. Remove the
  development certificate from the browser or system trust store separately if
  it was added there (`certutil -d sql:$HOME/.pki/nssdb -D -n "Formularly localhost"`).

The web app also keeps its own data in the browser: saved settings and the
equation history are in `localStorage`, and the service worker cache is in
Cache Storage, scoped to the address the app was served from
(`http://127.0.0.1:8000` or `https://localhost:8443`). Clear that site's data
from the browser's site settings to remove it.
