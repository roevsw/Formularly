#!/bin/sh
# Remove a Formularly installation made by install.sh.
set -eu

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
. "$SCRIPT_DIR/build_common.sh"

usage() {
    cat <<'USAGE'
Usage: uninstall.sh [OPTIONS]

Remove Formularly and its desktop integration files.

Options:
  --prefix DIR          Prefix used for the installation (default: $HOME/.local)
  --system              Use /usr/local as the prefix
  --destdir DIR         Remove files staged under DIR
  --keep-associations   Leave the .eqe and formularly:// entries in mimeapps.list
  --purge               Also remove Formularly's per-user config, cache and state folders
  -q, --quiet           Print less output
  -h, --help            Show this help
USAGE
}

PREFIX=""
DESTDIR=${DESTDIR:-}
SYSTEM=0
QUIET=0
KEEP_ASSOCIATIONS=0
PURGE=0

while [ $# -gt 0 ]; do
    case $1 in
        --prefix)
            [ $# -ge 2 ] || { echo "uninstall.sh: --prefix needs a directory" >&2; exit 2; }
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
            [ $# -ge 2 ] || { echo "uninstall.sh: --destdir needs a directory" >&2; exit 2; }
            DESTDIR=$2
            shift 2
            ;;
        --destdir=*)
            DESTDIR=${1#*=}
            shift
            ;;
        --keep-associations)
            KEEP_ASSOCIATIONS=1
            shift
            ;;
        --purge)
            PURGE=1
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
            echo "uninstall.sh: unknown option: $1" >&2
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
            echo "uninstall.sh: HOME is not set; pass --prefix" >&2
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
if [ -n "$DESTDIR" ]; then
    DATADIR="$PREFIX/share"
elif [ "$PREFIX" = "${HOME:-}/.local" ]; then
    DATADIR="${XDG_DATA_HOME:-$HOME/.local/share}"
else
    DATADIR="$PREFIX/share"
fi
DATADIR=${DATADIR%/}

APP_DEST="$DESTDIR$PREFIX/lib/formularly"
BIN_FILE="$DESTDIR$PREFIX/bin/formularly"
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

removed=0
remove_file() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        rm -f "$1"
        removed=$((removed + 1))
    fi
}

remove_file "$BIN_FILE"
if [ -d "$APP_DEST" ]; then
    rm -rf "$APP_DEST"
    removed=$((removed + 1))
fi
remove_file "$APPS_DIR/formularly.desktop"
remove_file "$MIME_DIR/formularly.xml"
remove_file "$METAINFO_DIR/org.formularly.Formularly.metainfo.xml"
remove_file "$MAN_DIR/formularly.1"
remove_file "$MAN_DIR/formularly.1.gz"
for size in 16 24 32 48 64 128 256 512; do
    remove_file "$ICON_ROOT/${size}x${size}/apps/formularly.png"
    remove_file "$ICON_ROOT/${size}x${size}/mimetypes/application-x-formularly-eqe.png"
done
if [ -d "$DOC_DIR" ]; then
    rm -rf "$DOC_DIR"
    removed=$((removed + 1))
fi

if [ -z "$DESTDIR" ]; then
    if command -v update-mime-database >/dev/null 2>&1 && [ -d "$DATA_ROOT/mime" ]; then
        update-mime-database "$DATA_ROOT/mime" >/dev/null 2>&1 || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1 && [ -d "$APPS_DIR" ]; then
        update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
    fi
    if [ -f "$ICON_ROOT/index.theme" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f "$ICON_ROOT" >/dev/null 2>&1 || true
    fi
    if [ "$KEEP_ASSOCIATIONS" != 1 ]; then
        config_file="${XDG_CONFIG_HOME:-${HOME:-}/.config}/mimeapps.list"
        if [ -f "$config_file" ]; then
            tmp_file="${config_file}.formularly.$$"
            awk '
                /^[[:space:]]*#/ || index($0, "=") == 0 { print; next }
                index($0, "formularly.desktop") == 0 { print; next }
                {
                    eq = index($0, "=")
                    key = substr($0, 1, eq)
                    value = substr($0, eq + 1)
                    count = split(value, parts, ";")
                    handlers = ""
                    for (i = 1; i <= count; i++) {
                        item = parts[i]
                        gsub(/^[[:space:]]+|[[:space:]]+$/, "", item)
                        if (item == "" || item == "formularly.desktop") continue
                        handlers = handlers (handlers == "" ? "" : ";") item
                    }
                    if (handlers != "") print key "=" handlers ";"
                }
            ' "$config_file" > "$tmp_file"
            cat "$tmp_file" > "$config_file"
            rm -f "$tmp_file"
        fi
    fi
    if [ "$PURGE" = 1 ] && [ -n "${HOME:-}" ]; then
        rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/formularly" \
               "${XDG_CACHE_HOME:-$HOME/.cache}/formularly" \
               "${XDG_STATE_HOME:-$HOME/.local/state}/formularly" \
               "${XDG_DATA_HOME:-$HOME/.local/share}/formularly/certificates"
    fi
fi

say "Removed Formularly from $PREFIX ($removed item group(s))"
