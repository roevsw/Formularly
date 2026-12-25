#!/bin/sh
# Build a self-contained Formularly AppImage around the native executable.
set -eu

umask 022

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
. "$SCRIPT_DIR/build_common.sh"

usage() {
    cat <<'USAGE'
Usage: build_appimage.sh [OPTIONS]

Build dist/linux/Formularly-<version>-<arch>.AppImage.  The AppImage bundles
the native executable, the web application, Office add-ins, data files,
examples and desktop integration files.

Options:
  --version VERSION       Package version (default: PRODUCT_VERSION in formularly-core)
  --arch ARCH             x86_64 or aarch64 (default: uname -m)
  --binary FILE           Use this prebuilt formularly executable
  --window-binary FILE    Use this prebuilt formularly-window executable
  --output-dir DIR        Directory for the AppImage (default: REPO/dist/linux)
  --appimagetool PATH     Use this appimagetool executable
  --keep-stage            Keep the AppDir and print its path
  -q, --quiet             Print less output
  -h, --help              Show this help
USAGE
}

VERSION=""
ARCH=""
BINARY_ARG=""
WINDOW_BINARY_ARG=""
OUTPUT_DIR=""
APPIMAGETOOL=${APPIMAGETOOL:-}
KEEP_STAGE=0
QUIET=0

while [ $# -gt 0 ]; do
    case $1 in
        --version)
            [ $# -ge 2 ] || { echo "build_appimage.sh: --version needs a value" >&2; exit 2; }
            VERSION=$2
            shift 2
            ;;
        --version=*)
            VERSION=${1#*=}
            shift
            ;;
        --arch)
            [ $# -ge 2 ] || { echo "build_appimage.sh: --arch needs a value" >&2; exit 2; }
            ARCH=$2
            shift 2
            ;;
        --arch=*)
            ARCH=${1#*=}
            shift
            ;;
        --binary)
            [ $# -ge 2 ] || { echo "build_appimage.sh: --binary needs a file" >&2; exit 2; }
            BINARY_ARG=$2
            shift 2
            ;;
        --binary=*)
            BINARY_ARG=${1#*=}
            shift
            ;;
        --window-binary)
            [ $# -ge 2 ] || { echo "build_appimage.sh: --window-binary needs a file" >&2; exit 2; }
            WINDOW_BINARY_ARG=$2
            shift 2
            ;;
        --window-binary=*)
            WINDOW_BINARY_ARG=${1#*=}
            shift
            ;;
        --output-dir)
            [ $# -ge 2 ] || { echo "build_appimage.sh: --output-dir needs a directory" >&2; exit 2; }
            OUTPUT_DIR=$2
            shift 2
            ;;
        --output-dir=*)
            OUTPUT_DIR=${1#*=}
            shift
            ;;
        --appimagetool)
            [ $# -ge 2 ] || { echo "build_appimage.sh: --appimagetool needs a path" >&2; exit 2; }
            APPIMAGETOOL=$2
            shift 2
            ;;
        --appimagetool=*)
            APPIMAGETOOL=${1#*=}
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
            echo "build_appimage.sh: unknown option: $1" >&2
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
    ARCH=$(uname -m)
fi
case $ARCH in
    x86_64|amd64) APPIMAGE_ARCH=x86_64 ;;
    aarch64|arm64) APPIMAGE_ARCH=aarch64 ;;
    *) echo "build_appimage.sh: unsupported architecture: $ARCH" >&2; exit 2 ;;
esac
case $(uname -m 2>/dev/null || printf unknown) in
    x86_64|amd64) HOST_APPIMAGE_ARCH=x86_64 ;;
    aarch64|arm64) HOST_APPIMAGE_ARCH=aarch64 ;;
    *) HOST_APPIMAGE_ARCH=$(uname -m) ;;
esac
if [ -z "$BINARY_ARG" ] && [ -z "${FORMULARLY_BINARY:-}" ] && [ "$APPIMAGE_ARCH" != "$HOST_APPIMAGE_ARCH" ]; then
    echo "build_appimage.sh: pass --binary FILE when building $APPIMAGE_ARCH on $HOST_APPIMAGE_ARCH" >&2
    exit 2
fi
BINARY=$(ensure_binary "$REPO_ROOT" "$BINARY_ARG")
validate_elf_binary "$BINARY" "$APPIMAGE_ARCH" build_appimage.sh
if [ -z "$OUTPUT_DIR" ]; then
    OUTPUT_DIR="$REPO_ROOT/dist/linux"
fi
mkdir -p "$OUTPUT_DIR"
OUTPUT_DIR=$(CDPATH='' cd -- "$OUTPUT_DIR" && pwd -P)

CACHE_DIR=${FORMULARLY_BUILD_CACHE:-${XDG_CACHE_HOME:-${HOME:-/tmp}/.cache}/formularly-build}
case $CACHE_DIR in
    /*) ;;
    *) CACHE_DIR="$PWD/$CACHE_DIR" ;;
esac

download_file() {
    url=$1
    target=$2
    mkdir -p "$(dirname -- "$target")"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --retry 2 --max-time 300 -o "$target.part" "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$target.part" "$url"
    else
        echo "build_appimage.sh: curl or wget is required to download $url" >&2
        return 1
    fi
    mv -f "$target.part" "$target"
}

resolve_appimagetool() {
    if [ -n "$APPIMAGETOOL" ]; then
        tool=$APPIMAGETOOL
        case $tool in
            /*) ;;
            *)
                if [ -f "$PWD/$tool" ]; then
                    tool="$PWD/$tool"
                else
                    found=$(command -v "$tool" 2>/dev/null || true)
                    if [ -n "$found" ]; then
                        case $found in
                            /*) tool=$found ;;
                            *) tool="$PWD/$found" ;;
                        esac
                    fi
                fi
                ;;
        esac
        if [ ! -x "$tool" ]; then
            echo "build_appimage.sh: appimagetool is not executable: $APPIMAGETOOL" >&2
            return 1
        fi
        if "$tool" --version >/dev/null 2>&1; then
            printf '%s\n' "$tool"
            return 0
        fi
        extract_dir="$CACHE_DIR/appimagetool-${APPIMAGE_ARCH}"
        rm -rf "$extract_dir"
        mkdir -p "$extract_dir"
        if (cd "$extract_dir" && "$tool" --appimage-extract >/dev/null 2>&1) &&
            [ -x "$extract_dir/squashfs-root/AppRun" ]; then
            printf '%s\n' "$extract_dir/squashfs-root/AppRun"
            return 0
        fi
        echo "build_appimage.sh: could not run or extract $APPIMAGETOOL" >&2
        return 1
    fi
    if command -v appimagetool >/dev/null 2>&1; then
        command -v appimagetool
        return 0
    fi
    tool="$CACHE_DIR/appimagetool-${APPIMAGE_ARCH}.AppImage"
    if [ ! -x "$tool" ]; then
        if [ "$QUIET" != 1 ]; then
            echo "Downloading appimagetool (${APPIMAGE_ARCH})..." >&2
        fi
        download_file "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${APPIMAGE_ARCH}.AppImage" "$tool"
        chmod +x "$tool"
    fi
    extract_dir="$CACHE_DIR/appimagetool-${APPIMAGE_ARCH}"
    if "$tool" --version >/dev/null 2>&1; then
        printf '%s\n' "$tool"
        return 0
    fi
    rm -rf "$extract_dir"
    mkdir -p "$extract_dir"
    if (cd "$extract_dir" && "$tool" --appimage-extract >/dev/null 2>&1) &&
        [ -x "$extract_dir/squashfs-root/AppRun" ]; then
        printf '%s\n' "$extract_dir/squashfs-root/AppRun"
        return 0
    fi
    echo "build_appimage.sh: could not run appimagetool from $tool" >&2
    return 1
}

APPIMAGETOOL_BIN=$(resolve_appimagetool)

WORK=$(mktemp -d "${TMPDIR:-/tmp}/formularly-appimage.XXXXXX")
cleanup() {
    if [ "$KEEP_STAGE" = 1 ]; then
        echo "AppDir: $WORK/Formularly.AppDir"
    else
        rm -rf "$WORK"
    fi
}
trap cleanup EXIT HUP INT TERM

APPDIR="$WORK/Formularly.AppDir"
if [ -n "$WINDOW_BINARY_ARG" ]; then
    "$SCRIPT_DIR/install.sh" --prefix /usr --destdir "$APPDIR" --no-register --quiet --binary "$BINARY" --window-binary "$WINDOW_BINARY_ARG"
else
    "$SCRIPT_DIR/install.sh" --prefix /usr --destdir "$APPDIR" --no-register --quiet --binary "$BINARY"
fi
install -m 644 "$SCRIPT_DIR/formularly-appimage.desktop" "$APPDIR/usr/share/applications/formularly.desktop"
install -m 755 "$SCRIPT_DIR/appimage/AppRun" "$APPDIR/AppRun"
install -m 644 "$SCRIPT_DIR/formularly-appimage.desktop" "$APPDIR/formularly.desktop"
install -m 644 "$SCRIPT_DIR/hicolor/512x512/apps/formularly.png" "$APPDIR/formularly.png"
cp -f "$SCRIPT_DIR/hicolor/512x512/apps/formularly.png" "$APPDIR/.DirIcon"
chmod -R a+rX "$APPDIR"
chmod 755 "$APPDIR/AppRun" "$APPDIR/usr/bin/formularly" "$APPDIR/usr/lib/formularly/formularly" "$APPDIR/usr/lib/formularly/formularly-window"

OUT="$OUTPUT_DIR/Formularly-${VERSION}-${APPIMAGE_ARCH}.AppImage"
rm -f "$OUT"
ARCH="$APPIMAGE_ARCH" "$APPIMAGETOOL_BIN" --no-appstream --comp zstd "$APPDIR" "$OUT" >/dev/null
if [ ! -f "$OUT" ] || [ ! -s "$OUT" ]; then
    echo "build_appimage.sh: appimagetool did not write $OUT" >&2
    exit 1
fi
if [ ! -x "$OUT" ]; then
    echo "build_appimage.sh: appimagetool did not mark $OUT executable" >&2
    exit 1
fi
if [ "$QUIET" != 1 ]; then
    echo "Built $OUT ($(du -h "$OUT" | awk '{print $1}'))"
fi
