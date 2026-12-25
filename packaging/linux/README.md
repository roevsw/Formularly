# Formularly on Linux

This directory contains the Linux desktop integration and package recipes for
the native Formularly application: a freedesktop launcher entry, MIME
information for `.eqe` files and `formularly://` links, AppStream metadata, a
hicolor icon set, a manual page, an XDG-aware per-user installer, and build
scripts for Debian packages and AppImages.

The application itself is the native `formularly` executable built from the
Rust workspace. It serves the JavaScript editor, mathematics and chemistry
engines, Office add-ins, document export and tool API. The installed
application does not need a Python runtime or packages.

## Build the native executable

From the project root:

```sh
cargo build --release -p formularly-cli
```

The executable is written to `target/release/formularly`, or under
`$CARGO_TARGET_DIR/release/formularly` when `CARGO_TARGET_DIR` is set. The
installer and package builders use that executable automatically, or take an
explicit `--binary FILE` / `FORMULARLY_BINARY=FILE`.

## Install for one user

```sh
./packaging/linux/install.sh
```

The default prefix is `~/.local`. The executable and application files are
copied to `~/.local/lib/formularly`:

```
~/.local/lib/formularly/
  formularly                 native executable
  app/                       web application and JavaScript engines
  data/                      element, reaction and calculator data
  office/                    Word and PowerPoint add-ins
  examples/                  example equations and documents
  LICENSE
  README.md
  THIRD_PARTY_NOTICES.md
```

The command is installed as `~/.local/bin/formularly`, a small POSIX shell
wrapper that sets `FORMULARLY_ROOT` to the bundled application directory and
executes the bundled native executable. Desktop integration files go to the
XDG data directory (usually `~/.local/share`):

| File | Purpose |
| --- | --- |
| `applications/formularly.desktop` | Menu entry and `formularly open %u` handler for `.eqe` files and `formularly://` links |
| `mime/packages/formularly.xml` | Shared MIME type `application/x-formularly-eqe` |
| `metainfo/org.formularly.Formularly.metainfo.xml` | AppStream metadata |
| `icons/hicolor/*/apps/formularly.png` | Icons from 16 to 512 pixels |
| `icons/hicolor/*/mimetypes/application-x-formularly-eqe.png` | MIME icon for `.eqe` files from 16 to 512 pixels |
| `man/man1/formularly.1` | Manual page |
| `doc/formularly/` | License, notices and README |

`install.sh` updates the MIME and desktop databases, refreshes the icon cache
when an `index.theme` is present, and sets `formularly.desktop` as the default
handler for both `application/x-formularly-eqe` and
`x-scheme-handler/formularly` with `xdg-mime default`. The generated desktop
entry uses the absolute path of the installed launcher, quoted when the prefix
contains spaces, so it works even when `~/.local/bin` is not on the session
`PATH`.

Options:

```sh
./packaging/linux/install.sh --prefix "$HOME/apps/formularly"
./packaging/linux/install.sh --system             # /usr/local, run with the privileges it needs
./packaging/linux/install.sh --destdir /tmp/stage --no-register
./packaging/linux/install.sh --binary target/release/formularly
./packaging/linux/install.sh --quiet
```

`--destdir` stages files without touching databases or user associations, which
is how the package builders reuse the installer.

To remove an installation use the matching prefix:

```sh
./packaging/linux/uninstall.sh
./packaging/linux/uninstall.sh --purge     # also removes ~/.config/formularly, cache and state folders
./packaging/linux/uninstall.sh --keep-associations
```

The uninstaller removes only Formularly's files, strips Formularly entries from
`mimeapps.list` while keeping other handlers, and leaves unrelated files in the
same directories alone.

## Start and open equations

```sh
formularly                                  # native window (or `formularly serve --open` for the web version)
formularly --port 9000                      # start the local service on port 9000
formularly ~/Documents/equation.eqe         # open an equation file in the launcher
formularly 'formularly://edit?file=/home/ada/equation.eqe'
formularly 'formularly://edit?latex=x%5E2%20%2B%201'
formularly serve --no-window --port 8000    # background service, prints the address
formularly serve --open --port 9000         # start and open the browser window
formularly --new-instance                   # ignore an instance already on the port
formularly serve --https --mcp-port 8765    # HTTPS for Office add-ins plus MCP HTTP
formularly selftest
formularly --version
```

The service binds to `127.0.0.1` by default and picks a free port when the
default port is occupied by another program. An explicit `--port` that is
occupied is reported instead of being replaced. When an instance is already
listening on the default port, `formularly serve` reports its address and
exits; `--new-instance` skips this reuse. A running service writes the local
instance state file used by the handoff layer (normally
`$XDG_RUNTIME_DIR/formularly/instance.json`, or
`$XDG_STATE_HOME/formularly/runtime/instance.json` when no runtime directory is
set) and removes it on exit.

A `.eqe`, `.json`, `.eqp`, `.tex`, `.latex`, `.txt`, `.mml` or `.xml` file is
read as UTF-8 and loaded through the same file path as the Open button.
`formularly://edit?file=...` and `formularly://edit?latex=...` links are
dispatched by `formularly open`; an unreadable file or unsupported address
exits with status 2 and a message.

### Desktop and protocol handoff

The installed `.desktop` entry calls `formularly open %u`, which uses the
native handoff dispatcher. The dispatcher discovers the running service through
its private instance state file, validates the file or `formularly://` address
and delivers it with a per-launch bearer token. When no service is running it
starts one detached unless `--no-start` is given.

```sh
formularly open ~/Documents/equation.eqe --mode panel
formularly open 'formularly://edit?file=/home/ada/equation.eqe&mode=window&origin=desktop'
formularly open ~/Documents/equation.eqe --print-url --json
formularly open ~/Documents/equation.eqe --no-start
```

`--mode panel|window` chooses the open window or a separate window,
`--origin LABEL` records a source label, `--port N` selects the port used when
starting a server (0 picks a free port), `--state-dir DIR` overrides the
instance state directory, and `--no-browser`/`--print-url`/`--json` control
output. Exit status is 0 for a delivered request or opened address, 2 for an
invalid address or document, 3 when Formularly is not running and `--no-start`
was given, 4 for a delivery failure and 5 when the service could not start.

Environment variables: `FORMULARLY_ROOT` points the installed wrapper at the
application directory, `FORMULARLY_BINARY` selects a different native
executable, `FORMULARLY_APP_DIR` overrides the application directory for the
native executable, `FORMULARLY_RUNTIME_DIR` overrides the instance state
directory, `FORMULARLY_TLS_DIR` overrides the certificate directory, and
`BROWSER` is honoured by `xdg-open` when opening the editor.

With `--https` the development certificate and key are kept in the per-user
certificate directory (`$XDG_DATA_HOME/formularly/certificates`, or
`FORMULARLY_TLS_DIR`/`FORMULARLY_HOME/certificates`) so the application
installation can stay read-only.

## Build a Debian package

```sh
./packaging/linux/build_deb.sh
# dist/linux/formularly_0.4.1.0_amd64.deb
```

Options: `--version`, `--arch` (default: the host Debian architecture, for
example `amd64` or `arm64`), `--binary`, `--output-dir` and `--keep-stage`.

The package installs under `/usr/lib/formularly` and `/usr/bin/formularly`,
with the desktop entry, MIME XML, AppStream metadata, man page, icons,
examples and documentation in their standard `/usr/share` locations. Runtime
dependencies are `libc6` and `libgcc-s1`; the `libc6` minimum version is read
from the executable's GLIBC symbol versions with `readelf` or `objdump` and
written to the control file, so the package declares the glibc release the
binary really needs. `xdg-utils` and a browser are recommended. The installer
and both package builders check that the executable is a Linux ELF file, and
the package builders also check that it matches the requested architecture, so
a file that is not a Linux ELF executable or is built for another architecture
is refused. The package contains no Python runtime or Python dependencies.
Maintainer scripts call `update-mime-database`, `update-desktop-database` and
`gtk-update-icon-cache` when those commands exist. The package metadata,
md5sums and Debian copyright file are generated during the build.

## Build an AppImage

```sh
./packaging/linux/build_appimage.sh
# dist/linux/Formularly-0.4.1.0-x86_64.AppImage
```

The AppImage bundles the native executable plus `app/`, `office/`, `data/`,
`examples/`, documentation and desktop integration files. It does not need a
system Python installation.

The build needs either a working `appimagetool` on `PATH` or network access to
download it; pass `--appimagetool PATH` or set `APPIMAGETOOL` to select a local
copy. Downloads are cached in `${XDG_CACHE_HOME:-~/.cache}/formularly-build`;
override that with `FORMULARLY_BUILD_CACHE`.

Options:

* `--arch x86_64|aarch64` (default: `uname -m`)
* `--binary FILE` selects a prebuilt native executable
* `--appimagetool PATH` selects the packaging tool (also `APPIMAGETOOL`)
* `--keep-stage`, `--output-dir DIR`, `--version VERSION`, `--quiet`

`AppRun` adds `usr/bin` to `PATH` and starts the installed wrapper, including
the `formularly open` handoff command. The AppImage root contains
`formularly.desktop` (with `Exec=formularly open %u`), `formularly.png`,
`.DirIcon` and the AppStream metadata under `usr/share/metainfo`. Because
AppImage files do not install MIME registrations by themselves, use the `.deb`
or `install.sh` when double-click associations are wanted system-wide;
launchers that integrate AppImages pick up the bundled desktop entry.

## Checks

The Linux packaging checks stage installs into temporary directories, inspect
every generated file, run the installed wrapper and bundled executable without
a display, exercise `.eqe` and `formularly://` handoff, reuse of a running
instance, HTTPS certificate creation and uninstall cleanup, and build and
inspect the Debian package and AppImage layout.

```sh
python3 -m unittest tests.test_linux_packaging -v
```

The real AppImage extraction check runs when `FORMULARLY_TEST_APPIMAGE=1` or
`APPIMAGETOOL` is set; otherwise it reports as skipped. The AppImage staging
layout is always checked with a local tool stub. Other checks skip cleanly when
`appstreamcli`, `groff`, `xdg-mime`, `dpkg-deb` or a Chromium browser for the
web-version browser checks; the native window host needs `libwebkit2gtk-4.1-0`
optional browser check are not installed.

Manual checks that are useful on a real desktop session:

```sh
./packaging/linux/install.sh
xdg-mime query default application/x-formularly-eqe
xdg-mime query default x-scheme-handler/formularly
desktop-file-validate ~/.local/share/applications/formularly.desktop
appstreamcli validate ~/.local/share/metainfo/org.formularly.Formularly.metainfo.xml
formularly ~/path/to/equation.eqe
```

On Debian or Ubuntu the package can be inspected and installed with:

```sh
dpkg-deb --info dist/linux/formularly_0.4.1.0_amd64.deb
dpkg-deb --contents dist/linux/formularly_0.4.1.0_amd64.deb
sudo apt install ./dist/linux/formularly_0.4.1.0_amd64.deb
```

## Behaviour notes

* The desktop entry declares both `application/x-formularly-eqe` and
  `x-scheme-handler/formularly`; the MIME XML registers the `*.eqe` glob as a
  subclass of `application/json`.
* Icons are copied from the generated hicolor tree into the standard sizes.
* Generated files contain only the application assets, examples and documentation.
* The launcher wrapper resolves its own location, so an installation remains
  usable from a moved directory or a staged `--destdir` tree.
* `install.sh` and `uninstall.sh` use only POSIX shell, `sed`, `awk`, `tar`,
  `install` and the standard XDG desktop tools; `build_deb.sh` also needs
  `dpkg-deb`, `md5sum`, `gzip`, `od`, and `readelf` or `objdump` (binutils);
  `build_appimage.sh` needs `appimagetool` (or `curl`/`wget` to download it
  into the build cache on first use).
