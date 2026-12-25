#!/bin/bash
# Sign Formularly.app with a Developer ID Application identity. Nested
# libraries, frameworks, helper apps and Mach-O executables are signed first,
# then the bundle itself with the hardened runtime and a secure timestamp.
#
# Environment:
#   FORMULARLY_MACOS_IDENTITY      Developer ID Application identity
#   FORMULARLY_MACOS_ENTITLEMENTS  optional entitlements plist for the bundle
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

IDENTITY="${FORMULARLY_MACOS_IDENTITY:-}"
ENTITLEMENTS="${FORMULARLY_MACOS_ENTITLEMENTS:-}"
USE_TIMESTAMP=1
DO_VERIFY=1
DO_ASSESS=0
DRY_RUN=0

usage() {
    cat <<'USAGE'
Sign a Formularly.app bundle and verify the signature.

Usage: sign.sh [options] APP.app

Options:
  --identity NAME       Developer ID Application identity
                        (default: FORMULARLY_MACOS_IDENTITY)
  --entitlements FILE   entitlements plist applied to the bundle
                        (default: FORMULARLY_MACOS_ENTITLEMENTS)
  --no-timestamp        omit the secure timestamp from signatures
  --no-verify           skip the codesign verification after signing
  --assess              also run the Gatekeeper assessment (spctl)
  --dry-run             print the commands without running them
  -h, --help            show this help
USAGE
}

need_value() {
    if [ $# -lt 2 ] || [ -z "${2:-}" ]; then
        printf 'error: %s needs a value\n' "$1" >&2
        exit 2
    fi
}

while [ $# -gt 0 ]; do
    case "$1" in
        --identity) need_value "$@"; IDENTITY="$2"; shift 2 ;;
        --entitlements) need_value "$@"; ENTITLEMENTS="$2"; shift 2 ;;
        --no-timestamp) USE_TIMESTAMP=0; shift ;;
        --no-verify) DO_VERIFY=0; shift ;;
        --assess) DO_ASSESS=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) printf 'error: unknown option %s\n' "$1" >&2; exit 2 ;;
        *) break ;;
    esac
done

if [ $# -ne 1 ]; then
    printf 'error: one .app bundle path is required\n' >&2
    usage >&2
    exit 2
fi
APP="$1"
case "$APP" in
    *.app) ;;
    *) die "expected a .app bundle: $APP" ;;
esac
[ -d "$APP" ] || die "app bundle not found: $APP"
if [ -z "$IDENTITY" ]; then
    printf 'error: --identity or FORMULARLY_MACOS_IDENTITY is required\n' >&2
    exit 2
fi
if [ -n "$ENTITLEMENTS" ] && [ ! -f "$ENTITLEMENTS" ]; then
    die "entitlements file not found: $ENTITLEMENTS"
fi
require_tool codesign

sign_code() {
    target="$1"
    extra_entitlements="$2"
    args=(codesign --force --options runtime --sign "$IDENTITY")
    if [ "$USE_TIMESTAMP" -eq 1 ]; then
        args+=(--timestamp)
    fi
    if [ -n "$extra_entitlements" ]; then
        args+=(--entitlements "$extra_entitlements")
    fi
    args+=(-- "$target")
    run_cmd "${args[@]}"
}

signed=0
if [ -d "$APP/Contents/Frameworks" ]; then
    while IFS= read -r item; do
        [ -n "$item" ] || continue
        sign_code "$item" ""
        signed=$((signed + 1))
    done < <(find "$APP/Contents/Frameworks" -type f \( -name '*.dylib' -o -name '*.so' -o -name '*.node' \) 2>/dev/null | sort)
    while IFS= read -r item; do
        [ -n "$item" ] || continue
        sign_code "$item" ""
        signed=$((signed + 1))
    done < <(find "$APP/Contents/Frameworks" -type d -name '*.framework' -prune 2>/dev/null | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2-)
    while IFS= read -r item; do
        [ -n "$item" ] || continue
        [ "$item" = "$APP" ] && continue
        sign_code "$item" ""
        signed=$((signed + 1))
    done < <(find "$APP/Contents/Frameworks" -type d -name '*.app' -prune 2>/dev/null | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2-)
fi

if [ -d "$APP/Contents/MacOS" ]; then
    main_name=""
    if [ -f "$APP/Contents/Info.plist" ]; then
        main_name=$(sed -n '/<key>CFBundleExecutable<\/key>/{n;s/.*<string>\(.*\)<\/string>.*/\1/p;}' "$APP/Contents/Info.plist" | head -n 1)
    fi
    for item in "$APP/Contents/MacOS"/*; do
        [ -f "$item" ] || continue
        [ -x "$item" ] || continue
        [ "$(basename -- "$item")" = "$main_name" ] && continue
        if command -v file >/dev/null 2>&1 && file -b "$item" | grep -q 'Mach-O'; then
            sign_code "$item" ""
            signed=$((signed + 1))
        fi
    done
fi

sign_code "$APP" "$ENTITLEMENTS"
printf '[signed] %s (%s nested item(s))\n' "$APP" "$signed"

if [ "$DO_VERIFY" -eq 1 ]; then
    require_tool codesign
    run_cmd codesign --verify --deep --strict --verbose=2 -- "$APP"
    if [ "$DO_ASSESS" -eq 1 ]; then
        require_tool spctl
        run_cmd spctl -a -vvv -t exec "$APP"
    fi
    printf '[verified] %s\n' "$APP"
fi
