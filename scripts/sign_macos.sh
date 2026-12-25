#!/usr/bin/env bash
# Sign, notarize and verify Formularly's macOS artifacts.
#
# Usage: sign_macos.sh [options] <command> PATH
#
# Commands:
#   app APP                       sign nested code and the .app bundle, then verify
#   dmg APP_OR_DMG                sign an app, build and sign a DMG, then verify
#   pkg PKG                       sign a .pkg with productsign, then verify
#   notarize ARTIFACT             submit to the Apple notary service, staple and validate
#   verify ARTIFACT               run codesign/spctl/pkgutil checks
#
# Options:
#   --identity NAME               Developer ID Application identity (env FORMULARLY_MACOS_IDENTITY)
#   --installer-identity NAME     Developer ID Installer identity (env FORMULARLY_MACOS_INSTALLER_IDENTITY)
#   --notary-profile NAME         notarytool keychain profile (env FORMULARLY_NOTARY_PROFILE)
#   --entitlements FILE           entitlements plist applied to the main app bundle
#   --output PATH                 output path for dmg or pkg signing
#   --volume-name NAME            DMG volume name (default: app name)
#   --notarize                    also notarize, staple and validate after dmg/pkg
#   --stapled                     include stapler validation in verify
#   --no-timestamp                omit the secure timestamp from codesign signatures
#   --force                       replace an existing DMG
#   --dry-run                     print the commands without running them
#   -h, --help                    show this help
set -euo pipefail

IDENTITY="${FORMULARLY_MACOS_IDENTITY:-}"
INSTALLER_IDENTITY="${FORMULARLY_MACOS_INSTALLER_IDENTITY:-}"
NOTARY_PROFILE="${FORMULARLY_NOTARY_PROFILE:-}"
ENTITLEMENTS=""
OUTPUT=""
VOLUME_NAME=""
USE_TIMESTAMP=1
DRY_RUN=0
FORCE=0
DO_NOTARIZE=0
STAPLED=0

usage() {
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
}

need_value() {
    if [ $# -lt 2 ] || [ -z "${2:-}" ]; then
        echo "error: $1 needs a value" >&2
        exit 2
    fi
}

while [ $# -gt 0 ]; do
    case "$1" in
        --identity) need_value "$@"; IDENTITY="$2"; shift 2 ;;
        --installer-identity) need_value "$@"; INSTALLER_IDENTITY="$2"; shift 2 ;;
        --notary-profile) need_value "$@"; NOTARY_PROFILE="$2"; shift 2 ;;
        --entitlements) need_value "$@"; ENTITLEMENTS="$2"; shift 2 ;;
        --output) need_value "$@"; OUTPUT="$2"; shift 2 ;;
        --volume-name) need_value "$@"; VOLUME_NAME="$2"; shift 2 ;;
        --notarize) DO_NOTARIZE=1; shift ;;
        --stapled) STAPLED=1; shift ;;
        --no-timestamp) USE_TIMESTAMP=0; shift ;;
        --force) FORCE=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --)
            shift
            break
            ;;
        -*) echo "error: unknown option $1" >&2; exit 2 ;;
        *) break ;;
    esac
done

if [ $# -lt 2 ]; then
    echo "error: a command and an artifact path are required" >&2
    usage >&2
    exit 2
fi

COMMAND="$1"
TARGET="$2"
if [ $# -gt 2 ]; then
    echo "error: unexpected argument: $3" >&2
    exit 2
fi

quote_arg() {
    local value="$1"
    case "$value" in
        *[!A-Za-z0-9_@%+=:,./-]*)
            value="${value//\'/\'\\\'\'}"
            printf "'%s'" "$value"
            ;;
        *)
            printf '%s' "$value"
            ;;
    esac
}

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '+'
        local arg
        for arg in "$@"; do
            printf ' '
            quote_arg "$arg"
        done
        printf '\n'
        return 0
    fi
    "$@"
}

require_tool() {
    if [ "$DRY_RUN" -eq 1 ]; then
        return 0
    fi
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "error: $1 was not found; run this command on macOS with Xcode command line tools installed" >&2
        exit 1
    fi
}

require_identity() {
    if [ -z "$IDENTITY" ]; then
        echo "error: --identity or FORMULARLY_MACOS_IDENTITY is required" >&2
        exit 2
    fi
}

require_installer_identity() {
    if [ -z "$INSTALLER_IDENTITY" ]; then
        echo "error: --installer-identity or FORMULARLY_MACOS_INSTALLER_IDENTITY is required" >&2
        exit 2
    fi
}

require_notary_profile() {
    if [ -z "$NOTARY_PROFILE" ]; then
        echo "error: --notary-profile or FORMULARLY_NOTARY_PROFILE is required" >&2
        exit 2
    fi
}

sign_code() {
    local target="$1"
    local entitlements="$2"
    local args=(codesign --force --options runtime --sign "$IDENTITY")
    if [ "$USE_TIMESTAMP" -eq 1 ]; then
        args+=(--timestamp)
    fi
    if [ -n "$entitlements" ]; then
        args+=(--entitlements "$entitlements")
    fi
    args+=(-- "$target")
    run "${args[@]}"
}

sign_app() {
    local app="$1"
    case "$app" in
        *.app) ;;
        *) echo "error: expected a .app bundle: $app" >&2; exit 1 ;;
    esac
    if [ ! -d "$app" ]; then
        echo "error: app bundle not found: $app" >&2
        exit 1
    fi
    require_identity
    require_tool codesign
    if [ -n "$ENTITLEMENTS" ] && [ ! -f "$ENTITLEMENTS" ]; then
        echo "error: entitlements file not found: $ENTITLEMENTS" >&2
        exit 1
    fi
    local list
    list="$(mktemp "${TMPDIR:-/tmp}/formularly-macos-sign.XXXXXX")"
    if [ -d "$app/Contents/Frameworks" ]; then
        { find "$app/Contents/Frameworks" -type f \( -name '*.dylib' -o -name '*.so' -o -name '*.node' \) 2>/dev/null | sort; } >> "$list" || true
        {
            find "$app/Contents/Frameworks" -type d -name '*.framework' -prune 2>/dev/null \
                | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2-
        } >> "$list" || true
        {
            find "$app/Contents/Frameworks" -type d -name '*.app' -prune 2>/dev/null \
                | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2-
        } >> "$list" || true
    fi
    local signed=0
    local item
    while IFS= read -r item; do
        if [ -z "$item" ] || [ "$item" = "$app" ]; then
            continue
        fi
        sign_code "$item" ""
        signed=$((signed + 1))
    done < "$list"
    rm -f "$list"
    sign_code "$app" "$ENTITLEMENTS"
    echo "[signed] $app ($signed nested item(s))"
}

BUILT_DMG=""

build_dmg() {
    local app="$1"
    local name
    name="$(basename "$app" .app)"
    local dmg="$OUTPUT"
    if [ -z "$dmg" ]; then
        dmg="$(dirname "$app")/$name.dmg"
    fi
    if [ -z "$VOLUME_NAME" ]; then
        VOLUME_NAME="$name"
    fi
    if [ -e "$dmg" ] && [ "$FORCE" -ne 1 ]; then
        echo "error: $dmg already exists; pass --force to replace it" >&2
        exit 1
    fi
    require_tool hdiutil
    local args=(hdiutil create -volname "$VOLUME_NAME" -srcfolder "$app" -format UDZO "$dmg")
    if [ "$FORCE" -eq 1 ]; then
        args=(hdiutil create -volname "$VOLUME_NAME" -srcfolder "$app" -ov -format UDZO "$dmg")
    fi
    run "${args[@]}"
    BUILT_DMG="$dmg"
    echo "[built] $dmg"
}

sign_disk_image() {
    local dmg="$1"
    require_identity
    require_tool codesign
    local args=(codesign --force --sign "$IDENTITY")
    if [ "$USE_TIMESTAMP" -eq 1 ]; then
        args+=(--timestamp)
    fi
    args+=(-- "$dmg")
    run "${args[@]}"
    echo "[signed] $dmg"
}

SIGNED_PKG=""

sign_package() {
    local pkg="$1"
    require_installer_identity
    require_tool productsign
    local out="$OUTPUT"
    local temporary=""
    if [ -z "$out" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            out="$(dirname "$pkg")/$(basename "${pkg%.pkg}")-signed.pkg"
        else
            temporary="$(mktemp "${TMPDIR:-/tmp}/formularly-pkg.XXXXXX")"
            rm -f "$temporary"
            out="$temporary"
        fi
    fi
    local args=(productsign --sign "$INSTALLER_IDENTITY")
    if [ "$USE_TIMESTAMP" -eq 1 ]; then
        args+=(--timestamp)
    fi
    args+=("$pkg" "$out")
    run "${args[@]}"
    if [ -z "$OUTPUT" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            run mv "$out" "$pkg"
        else
            mv -f "$out" "$pkg"
        fi
        SIGNED_PKG="$pkg"
    else
        SIGNED_PKG="$out"
    fi
    echo "[signed] $pkg"
}

notarize_artifact() {
    local artifact="$1"
    require_notary_profile
    require_tool xcrun
    local submit="$artifact"
    local workdir=""
    case "$artifact" in
        *.app)
            require_tool ditto
            if [ "$DRY_RUN" -eq 1 ]; then
                submit="${TMPDIR:-/tmp}/$(basename "${artifact%.app}").zip"
            else
                workdir="$(mktemp -d "${TMPDIR:-/tmp}/formularly-notarize.XXXXXX")"
                submit="$workdir/$(basename "${artifact%.app}").zip"
            fi
            run ditto -c -k --keepParent "$artifact" "$submit"
            ;;
    esac
    run xcrun notarytool submit "$submit" --keychain-profile "$NOTARY_PROFILE" --wait
    run xcrun stapler staple "$artifact"
    run xcrun stapler validate "$artifact"
    if [ -n "$workdir" ]; then
        rm -rf "$workdir"
    fi
    echo "[notarized] $artifact"
}

verify_artifact() {
    local artifact="$1"
    case "$artifact" in
        *.app)
            require_tool codesign
            require_tool spctl
            run codesign --verify --deep --strict --verbose=2 -- "$artifact"
            run spctl -a -vvv -t exec "$artifact"
            if [ "$STAPLED" -eq 1 ]; then
                require_tool xcrun
                run xcrun stapler validate "$artifact"
            fi
            ;;
        *.dmg)
            require_tool codesign
            require_tool spctl
            run codesign --verify --verbose=2 -- "$artifact"
            run spctl -a -vvv -t open --context context:primary-signature "$artifact"
            if [ "$STAPLED" -eq 1 ]; then
                require_tool xcrun
                run xcrun stapler validate "$artifact"
            fi
            ;;
        *.pkg)
            require_tool pkgutil
            run pkgutil --check-signature "$artifact"
            if [ "$STAPLED" -eq 1 ]; then
                require_tool xcrun
                run xcrun stapler validate "$artifact"
            fi
            ;;
        *)
            echo "error: cannot verify $artifact (expected .app, .dmg or .pkg)" >&2
            exit 2
            ;;
    esac
    echo "[verified] $artifact"
}

case "$COMMAND" in
    app)
        sign_app "$TARGET"
        verify_artifact "$TARGET"
        ;;
    dmg)
        case "$TARGET" in
            *.app)
                sign_app "$TARGET"
                build_dmg "$TARGET"
                sign_disk_image "$BUILT_DMG"
                verify_artifact "$BUILT_DMG"
                if [ "$DO_NOTARIZE" -eq 1 ]; then
                    notarize_artifact "$BUILT_DMG"
                fi
                ;;
            *.dmg)
                sign_disk_image "$TARGET"
                verify_artifact "$TARGET"
                if [ "$DO_NOTARIZE" -eq 1 ]; then
                    notarize_artifact "$TARGET"
                fi
                ;;
            *)
                echo "error: dmg expects a .app or .dmg path" >&2
                exit 2
                ;;
        esac
        ;;
    pkg)
        sign_package "$TARGET"
        verify_artifact "$SIGNED_PKG"
        if [ "$DO_NOTARIZE" -eq 1 ]; then
            notarize_artifact "$SIGNED_PKG"
        fi
        ;;
    notarize)
        if [ -n "$OUTPUT" ]; then
            echo "error: --output is not used by the notarize command" >&2
            exit 2
        fi
        notarize_artifact "$TARGET"
        ;;
    verify)
        verify_artifact "$TARGET"
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        echo "error: unknown command: $COMMAND" >&2
        usage >&2
        exit 2
        ;;
esac
