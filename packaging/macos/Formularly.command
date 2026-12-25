#!/bin/sh
# Double-click launcher for macOS. Starts the native Formularly executable in
# the Terminal window so startup messages stay visible; pass --app-mode to
# launch Formularly.app through LaunchServices instead. The window stays open
# when startup fails so the message can be read.
set -eu

HERE=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
APP_MODE=0
PRINT_ONLY=0

while [ $# -gt 0 ]; do
    case "$1" in
        --app-mode|--open) APP_MODE=1; shift ;;
        --console) APP_MODE=0; shift ;;
        --print-command) PRINT_ONLY=1; shift ;;
        --) shift; break ;;
        -*) break ;;
        *) break ;;
    esac
done

quote_arg() {
    value=$1
    case "$value" in
        *[!A-Za-z0-9_@%+=:,./-]*)
            value=$(printf '%s' "$value" | sed "s/'/'\\\\''/g")
            printf "'%s'" "$value"
            ;;
        *)
            printf '%s' "$value"
            ;;
    esac
}

print_command() {
    first=1
    for arg in "$@"; do
        if [ "$first" -eq 1 ]; then
            first=0
        else
            printf ' '
        fi
        quote_arg "$arg"
    done
    printf '\n'
}

app_ok() {
    [ -n "$1" ] && [ -d "$1" ] && [ -x "$1/Contents/MacOS/formularly-bin" ]
}

find_app() {
    if [ -n "${FORMULARLY_APP:-}" ]; then
        if app_ok "$FORMULARLY_APP"; then
            (CDPATH='' cd -- "$FORMULARLY_APP" && pwd)
            return 0
        fi
    fi
    for candidate in \
        "$HERE/Formularly.app" \
        "$HERE/../Formularly.app" \
        "$HERE/../../dist/macos/Formularly.app" \
        "/Applications/Formularly.app" \
        "$HOME/Applications/Formularly.app"; do
        if app_ok "$candidate"; then
            (CDPATH='' cd -- "$candidate" && pwd)
            return 0
        fi
    done
    return 1
}

binary_ok() {
    [ -n "$1" ] && [ -f "$1" ] && [ -x "$1" ]
}

find_binary() {
    for candidate in \
        "$HERE/formularly-bin" \
        "$HERE/formularly" \
        "$HERE/../../native/target/release/formularly" \
        "$HERE/../../target/release/formularly" \
        "$HERE/../../native/target/debug/formularly"; do
        if binary_ok "$candidate"; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    command -v formularly 2>/dev/null || return 1
}

find_resource_root() {
    binary_dir=$(CDPATH='' cd -- "$(dirname -- "$1")" && pwd)
    depth=0
    while [ -n "$binary_dir" ] && [ "$binary_dir" != "/" ] && [ "$depth" -lt 6 ]; do
        if [ -d "$binary_dir/app" ] && [ -f "$binary_dir/app/index.html" ] && [ -d "$binary_dir/office" ]; then
            printf '%s\n' "$binary_dir"
            return 0
        fi
        binary_dir=$(dirname -- "$binary_dir")
        depth=$((depth + 1))
    done
    return 1
}

APP=""
if APP=$(find_app); then
    :
else
    APP=""
fi

BINARY=""
RESOURCES=""
if [ -n "${FORMULARLY_BIN:-}" ]; then
    if ! binary_ok "$FORMULARLY_BIN"; then
        printf 'Formularly: FORMULARLY_BIN is not executable: %s\n' "$FORMULARLY_BIN" >&2
        exit 1
    fi
    BINARY="$FORMULARLY_BIN"
elif [ -n "$APP" ]; then
    BINARY="$APP/Contents/MacOS/formularly-bin"
    RESOURCES="$APP/Contents/Resources"
elif BINARY=$(find_binary); then
    :
else
    BINARY=""
fi

if [ -z "$BINARY" ]; then
    printf 'Formularly: could not find Formularly.app or the formularly executable.\n' >&2
    printf 'Build the bundle with packaging/macos/build_app.sh or set FORMULARLY_BIN.\n' >&2
    if [ -t 0 ] && [ -t 1 ]; then
        printf '\nPress Return to close this window.'
        read -r _ || true
        printf '\n'
    fi
    exit 1
fi

if [ "$APP_MODE" -eq 1 ] && [ -z "$APP" ]; then
    printf 'Formularly: --app-mode needs a Formularly.app bundle; set FORMULARLY_APP or build it first.\n' >&2
    exit 1
fi

if [ -z "${FORMULARLY_ROOT:-}" ]; then
    if [ -n "$RESOURCES" ] && [ -d "$RESOURCES/app" ]; then
        FORMULARLY_ROOT="$RESOURCES"
        export FORMULARLY_ROOT
    elif root=$(find_resource_root "$BINARY"); then
        FORMULARLY_ROOT="$root"
        export FORMULARLY_ROOT
    fi
fi

status=0
if [ "$APP_MODE" -eq 1 ]; then
    if [ "$PRINT_ONLY" -eq 1 ]; then
        if [ $# -gt 0 ]; then
            print_command open -a "$APP" --args "$@"
        else
            print_command open -a "$APP"
        fi
        exit 0
    fi
    if [ $# -gt 0 ]; then
        open -a "$APP" --args "$@" || status=$?
    else
        open -a "$APP" || status=$?
    fi
else
    if [ "$PRINT_ONLY" -eq 1 ]; then
        print_command "$BINARY" "$@"
        exit 0
    fi
    "$BINARY" "$@" || status=$?
fi

if [ "$status" -ne 0 ]; then
    printf '\nFormularly exited with code %s.\n' "$status" >&2
    if [ -t 0 ] && [ -t 1 ]; then
        printf 'Press Return to close this window.'
        read -r _ || true
        printf '\n'
    fi
fi
exit "$status"
