#!/bin/sh
# Install the native Formularly application for the current user (default),
# or into a chosen prefix.
set -eu

umask 022

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
. "$SCRIPT_DIR/build_common.sh"

usage() {
    cat <<'USAGE'
Usage: install.sh [OPTIONS]

Install Formularly and its desktop integration files.

Options:
  --prefix DIR     Install under DIR (default: $HOME/.local, or /usr/local with --system)
  --system         Install under /usr/local instead of the per-user prefix
  --destdir DIR    Stage files under DIR without registering desktop databases
  --binary FILE    Use this prebuilt formularly executable instead of building one
  --window-binary FILE  Use this prebuilt formularly-window executable
  --no-register    Do not update MIME, icon or desktop databases or defaults
  -q, --quiet      Print less output
  -h, --help       Show this help

The native executable and application files are copied to
PREFIX/lib/formularly.  A launcher wrapper is installed as
PREFIX/bin/formularly.  For the default per-user prefix the desktop entry,
MIME information, icons and AppStream metadata go into $XDG_DATA_HOME
(usually ~/.local/share) and the .eqe and formularly:// associations are set
with xdg-mime.
USAGE
}

PREFIX=""
DESTDIR=${DESTDIR:-}
SYSTEM=0
NO_REGISTER=0
QUIET=0
BINARY_ARG=""
WINDOW_BINARY_ARG=""

while [ $# -gt 0 ]; do
    case $1 in
        --prefix)
            [ $# -ge 2 ] || { echo "install.sh: --prefix needs a directory" >&2; exit 2; }
            PREFIX=$2
            shift 2
            ;;
        --prefix=*)
            PREFIX=${1#*=}
            shift
            ;;
        --system)
            SYSTEM=1
            shift
            ;;
        --destdir)
            [ $# -ge 2 ] || { echo "install.sh: --destdir needs a directory" >&2; exit 2; }
            DESTDIR=$2
            shift 2
            ;;
        --destdir=*)
            DESTDIR=${1#*=}
            shift
            ;;
        --binary)
            [ $# -ge 2 ] || { echo "install.sh: --binary needs a file" >&2; exit 2; }
            BINARY_ARG=$2
            shift 2
            ;;
        --binary=*)
            BINARY_ARG=${1#*=}
            shift
            ;;
        --window-binary)
            [ $# -ge 2 ] || { echo "install.sh: --window-binary needs a file" >&2; exit 2; }
            WINDOW_BINARY_ARG=$2
            shift 2
            ;;
        --window-binary=*)
            WINDOW_BINARY_ARG=${1#*=}
            shift
            ;;
        --no-register)
            NO_REGISTER=1
            shift
            ;;
        -q|--quiet)
            QUIET=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "install.sh: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [ -z "$PREFIX" ]; then
    if [ "$SYSTEM" = 1 ]; then
        PREFIX=/usr/local
    else
        if [ -z "${HOME:-}" ]; then
            echo "install.sh: HOME is not set; pass --prefix" >&2
            exit 1
        fi
        PREFIX="$HOME/.local"
    fi
fi
case $PREFIX in
    /*) ;;
    *) PREFIX="$PWD/$PREFIX" ;;
esac
while [ "$PREFIX" != "/" ] && [ "${PREFIX%/}" != "$PREFIX" ]; do
    PREFIX=${PREFIX%/}
done
if [ -n "$DESTDIR" ]; then
    DESTDIR=${DESTDIR%/}
    case $DESTDIR in
        /*) ;;
        *) DESTDIR="$PWD/$DESTDIR" ;;
    esac
fi

REPO_ROOT=$(find_repo_root "$SCRIPT_DIR")
VERSION=$(product_version "$REPO_ROOT")
validate_version "$VERSION"
BINARY=$(ensure_binary "$REPO_ROOT" "$BINARY_ARG")
validate_elf_binary "$BINARY" "" install.sh
WINDOW_BINARY=$(ensure_window_binary "$REPO_ROOT" "$WINDOW_BINARY_ARG" "$BINARY")

if [ -n "$DESTDIR" ]; then
    DATADIR="$PREFIX/share"
elif [ "$PREFIX" = "${HOME:-}/.local" ]; then
    DATADIR="${XDG_DATA_HOME:-$HOME/.local/share}"
else
    DATADIR="$PREFIX/share"
fi
DATADIR=${DATADIR%/}

APP_DEST="$DESTDIR$PREFIX/lib/formularly"
BIN_DEST="$DESTDIR$PREFIX/bin"
DATA_ROOT="$DESTDIR$DATADIR"
APPS_DIR="$DATA_ROOT/applications"
MIME_DIR="$DATA_ROOT/mime/packages"
METAINFO_DIR="$DATA_ROOT/metainfo"
MAN_DIR="$DATA_ROOT/man/man1"
ICON_ROOT="$DATA_ROOT/icons/hicolor"
DOC_DIR="$DATA_ROOT/doc/formularly"

say() {
    if [ "$QUIET" != 1 ]; then
        printf '%s\n' "$*"
    fi
}

say "Installing Formularly $VERSION"
copy_runtime_tree "$REPO_ROOT" "$APP_DEST"
install -m 755 "$BINARY" "$APP_DEST/formularly"
install -m 755 "$WINDOW_BINARY" "$APP_DEST/formularly-window"
mkdir -p "$BIN_DEST"
install -m 755 "$SCRIPT_DIR/bin/formularly" "$BIN_DEST/formularly"

mkdir -p "$APPS_DIR" "$MIME_DIR" "$METAINFO_DIR" "$MAN_DIR" "$ICON_ROOT" "$DOC_DIR"
render_desktop "$SCRIPT_DIR/formularly.desktop.in" "$APPS_DIR/formularly.desktop" "$PREFIX/bin/formularly"
install -m 644 "$SCRIPT_DIR/mime/application-x-formularly-eqe.xml" "$MIME_DIR/formularly.xml"
render_metainfo "$SCRIPT_DIR/org.formularly.Formularly.metainfo.xml.in" \
    "$METAINFO_DIR/org.formularly.Formularly.metainfo.xml" "$VERSION"
render_manpage "$SCRIPT_DIR/formularly.1" "$MAN_DIR/formularly.1" "$VERSION"

for size in 16 24 32 48 64 128 256 512; do
    source_icon="$SCRIPT_DIR/hicolor/${size}x${size}/apps/formularly.png"
    source_mime="$SCRIPT_DIR/hicolor/${size}x${size}/mimetypes/application-x-formularly-eqe.png"
    if [ ! -f "$source_icon" ]; then
        echo "install.sh: missing icon $source_icon" >&2
        exit 1
    fi
    if [ ! -f "$source_mime" ]; then
        echo "install.sh: missing icon $source_mime" >&2
        exit 1
    fi
    mkdir -p "$ICON_ROOT/${size}x${size}/apps" "$ICON_ROOT/${size}x${size}/mimetypes"
    install -m 644 "$source_icon" "$ICON_ROOT/${size}x${size}/apps/formularly.png"
    install -m 644 "$source_mime" "$ICON_ROOT/${size}x${size}/mimetypes/application-x-formularly-eqe.png"
done

if [ -f "$REPO_ROOT/LICENSE" ]; then
    install -m 644 "$REPO_ROOT/LICENSE" "$DOC_DIR/LICENSE"
fi
if [ -f "$REPO_ROOT/THIRD_PARTY_NOTICES.md" ]; then
    install -m 644 "$REPO_ROOT/THIRD_PARTY_NOTICES.md" "$DOC_DIR/THIRD_PARTY_NOTICES.md"
fi
if [ -f "$REPO_ROOT/README.md" ]; then
    install -m 644 "$REPO_ROOT/README.md" "$DOC_DIR/README.md"
fi

if [ -z "$DESTDIR" ] && [ "$NO_REGISTER" != 1 ]; then
    if command -v update-mime-database >/dev/null 2>&1; then
        update-mime-database "$DATA_ROOT/mime" >/dev/null 2>&1 || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
    fi
    if [ -f "$ICON_ROOT/index.theme" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f "$ICON_ROOT" >/dev/null 2>&1 || true
    fi
    if command -v xdg-mime >/dev/null 2>&1; then
        mkdir -p "${XDG_CONFIG_HOME:-${HOME:-}/.config}"
        xdg-mime default formularly.desktop application/x-formularly-eqe >/dev/null 2>&1 || true
        xdg-mime default formularly.desktop x-scheme-handler/formularly >/dev/null 2>&1 || true
    else
        say "Note: xdg-mime is not installed; the .eqe file and formularly:// link handlers were not set as defaults."
    fi
    case ":${PATH:-}:" in
        *":$PREFIX/bin:"*) ;;
        *) say "Note: $PREFIX/bin is not on PATH; run $PREFIX/bin/formularly or add the directory to PATH." ;;
    esac
fi

say "Installed to $PREFIX"
say "  launcher:    $PREFIX/bin/formularly"
say "  application: $PREFIX/lib/formularly"
say "  window host: $APP_DEST/formularly-window"
if [ -z "$DESTDIR" ]; then
    say "Run 'formularly' to start the editor; uninstall with $SCRIPT_DIR/uninstall.sh"
fi
