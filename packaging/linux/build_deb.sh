#!/bin/sh
# Build a Debian .deb package for the native Formularly application.
set -eu

umask 022

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
. "$SCRIPT_DIR/build_common.sh"

usage() {
    cat <<'USAGE'
Usage: build_deb.sh [OPTIONS]

Build dist/linux/formularly_<version>_<arch>.deb.

Options:
  --version VERSION   Package version (default: PRODUCT_VERSION in formularly-core)
  --arch ARCH         Debian architecture (default: host architecture)
  --binary FILE       Use this prebuilt formularly executable
  --window-binary FILE  Use this prebuilt formularly-window executable
  --output-dir DIR    Directory for the package (default: REPO/dist/linux)
  --keep-stage        Keep the staging directory and print its path
  -q, --quiet         Print less output
  -h, --help          Show this help

The package bundles the native executable, the web application, Office
add-ins, data files, examples and desktop integration files.
USAGE
}

VERSION=""
ARCH=""
BINARY_ARG=""
WINDOW_BINARY_ARG=""
OUTPUT_DIR=""
KEEP_STAGE=0
QUIET=0

while [ $# -gt 0 ]; do
    case $1 in
        --version)
            [ $# -ge 2 ] || { echo "build_deb.sh: --version needs a value" >&2; exit 2; }
            VERSION=$2
            shift 2
            ;;
        --version=*)
            VERSION=${1#*=}
            shift
            ;;
        --arch)
            [ $# -ge 2 ] || { echo "build_deb.sh: --arch needs a value" >&2; exit 2; }
            ARCH=$2
            shift 2
            ;;
        --arch=*)
            ARCH=${1#*=}
            shift
            ;;
        --binary)
            [ $# -ge 2 ] || { echo "build_deb.sh: --binary needs a file" >&2; exit 2; }
            BINARY_ARG=$2
            shift 2
            ;;
        --binary=*)
            BINARY_ARG=${1#*=}
            shift
            ;;
        --window-binary)
            [ $# -ge 2 ] || { echo "build_deb.sh: --window-binary needs a file" >&2; exit 2; }
            WINDOW_BINARY_ARG=$2
            shift 2
            ;;
        --window-binary=*)
            WINDOW_BINARY_ARG=${1#*=}
            shift
            ;;
        --output-dir)
            [ $# -ge 2 ] || { echo "build_deb.sh: --output-dir needs a directory" >&2; exit 2; }
            OUTPUT_DIR=$2
            shift 2
            ;;
        --output-dir=*)
            OUTPUT_DIR=${1#*=}
            shift
            ;;
        --keep-stage)
            KEEP_STAGE=1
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
            echo "build_deb.sh: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

REPO_ROOT=$(find_repo_root "$SCRIPT_DIR")
if [ -z "$VERSION" ]; then
    VERSION=$(product_version "$REPO_ROOT")
fi
validate_version "$VERSION"
if [ -z "$ARCH" ]; then
    ARCH=$(host_debian_arch)
fi
case $ARCH in
    ''|*[!a-z0-9-]*) echo "build_deb.sh: invalid architecture: $ARCH" >&2; exit 2 ;;
esac
BINARY=$(ensure_binary "$REPO_ROOT" "$BINARY_ARG")
validate_elf_binary "$BINARY" "$ARCH" build_deb.sh
LIBC6_VERSION=$(required_glibc_version "$BINARY" build_deb.sh)
if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "build_deb.sh: dpkg-deb is required to build a .deb package" >&2
    exit 1
fi
if ! command -v md5sum >/dev/null 2>&1; then
    echo "build_deb.sh: md5sum is required to build a .deb package" >&2
    exit 1
fi
if ! command -v gzip >/dev/null 2>&1; then
    echo "build_deb.sh: gzip is required to build a .deb package" >&2
    exit 1
fi
if [ -z "$OUTPUT_DIR" ]; then
    OUTPUT_DIR="$REPO_ROOT/dist/linux"
fi
mkdir -p "$OUTPUT_DIR"
OUTPUT_DIR=$(CDPATH='' cd -- "$OUTPUT_DIR" && pwd -P)

WORK=$(mktemp -d "${TMPDIR:-/tmp}/formularly-deb.XXXXXX")
cleanup() {
    if [ "$KEEP_STAGE" = 1 ]; then
        echo "Staging directory: $WORK"
    else
        rm -rf "$WORK"
    fi
}
trap cleanup EXIT HUP INT TERM

STAGE="$WORK/root"
if [ -n "$WINDOW_BINARY_ARG" ]; then
    "$SCRIPT_DIR/install.sh" --prefix /usr --destdir "$STAGE" --no-register --quiet --binary "$BINARY" --window-binary "$WINDOW_BINARY_ARG"
else
    "$SCRIPT_DIR/install.sh" --prefix /usr --destdir "$STAGE" --no-register --quiet --binary "$BINARY"
fi

INSTALLED_SIZE=$(du -sk "$STAGE" | awk '{print $1}')
mkdir -p "$STAGE/DEBIAN"
render_control "$SCRIPT_DIR/deb/control.in" "$STAGE/DEBIAN/control" "$VERSION" "$ARCH" "$INSTALLED_SIZE" "$LIBC6_VERSION"
chmod 644 "$STAGE/DEBIAN/control"
install -m 755 "$SCRIPT_DIR/deb/postinst" "$STAGE/DEBIAN/postinst"
install -m 755 "$SCRIPT_DIR/deb/postrm" "$STAGE/DEBIAN/postrm"

DOC_DIR="$STAGE/usr/share/doc/formularly"
mkdir -p "$DOC_DIR"
HOLDER=$(sed -n 's/^Copyright (c) //p' "$REPO_ROOT/LICENSE" 2>/dev/null | head -n 1)
[ -n "$HOLDER" ] || HOLDER="Formularly Contributors"
{
    printf 'Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n'
    printf 'Upstream-Name: Formularly\n'
    printf 'Source: https://github.com/formularly/formularly\n'
    printf '\n'
    printf 'Files: *\n'
    printf 'Copyright: %s\n' "$HOLDER"
    printf 'License: MIT\n'
    awk '
        /^MIT License$/ { next }
        /^Copyright \(c\)/ { next }
        { lines[++count] = ($0 == "" ? " ." : " " $0) }
        END {
            start = 1
            while (start <= count && lines[start] == " .") start++
            for (i = start; i <= count; i++) print lines[i]
        }
    ' "$REPO_ROOT/LICENSE"
} > "$DOC_DIR/copyright"
chmod 644 "$DOC_DIR/copyright"

STAMP=$(LC_ALL=C date -R)
{
    printf 'formularly (%s) unstable; urgency=medium\n' "$VERSION"
    printf '\n'
    printf '  * Release %s.\n' "$VERSION"
    printf '\n'
    printf ' -- Formularly Contributors <noreply@formularly.invalid>  %s\n' "$STAMP"
} > "$DOC_DIR/changelog.Debian"
gzip -9n "$DOC_DIR/changelog.Debian"
gzip -9n "$STAGE/usr/share/man/man1/formularly.1"

(
    cd "$STAGE"
    find . -path ./DEBIAN -prune -o -type f -print0 \
        | LC_ALL=C sort -z \
        | xargs -0 md5sum \
        | sed 's#  \./#  #'
) > "$STAGE/DEBIAN/md5sums"
chmod 644 "$STAGE/DEBIAN/md5sums"

chmod -R a+rX "$STAGE"
chmod 755 "$STAGE/DEBIAN" "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm"
chmod 644 "$STAGE/DEBIAN/control" "$STAGE/DEBIAN/md5sums"

DEB="$OUTPUT_DIR/formularly_${VERSION}_${ARCH}.deb"
rm -f "$DEB"
if dpkg-deb --help 2>&1 | grep -q -- '--root-owner-group'; then
    dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$DEB" >/dev/null
else
    if ! command -v fakeroot >/dev/null 2>&1; then
        echo "build_deb.sh: this dpkg-deb needs fakeroot for non-root archive ownership" >&2
        exit 1
    fi
    fakeroot dpkg-deb -Zxz --build "$STAGE" "$DEB" >/dev/null
fi
if [ ! -f "$DEB" ] || [ ! -s "$DEB" ]; then
    echo "build_deb.sh: dpkg-deb did not write $DEB" >&2
    exit 1
fi
if [ "$QUIET" != 1 ]; then
    echo "Built $DEB ($(du -h "$DEB" | awk '{print $1}'))"
fi
