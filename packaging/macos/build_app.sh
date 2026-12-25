#!/bin/bash
# Assemble Formularly.app from the native Rust executable and the web assets.
#
# Usage: build_app.sh [options]
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

BINARY=""
WINDOW_BINARY=""
ARM64_BINARY=""
X64_BINARY=""
WINDOW_ARM64_BINARY=""
WINDOW_X64_BINARY=""
ARCH=""
OUTPUT=""
VERSION=""
BUNDLE_ID="com.formularly.app"
APP_NAME="Formularly"
EXECUTABLE="Formularly"
MINIMUM_SYSTEM="11.0"
LAUNCHER="auto"
DO_ZIP=0
DO_DMG=0
DRY_RUN=0

usage() {
    cat <<'USAGE'
Assemble Formularly.app from the native Rust executable and the web assets.

Usage: build_app.sh [options]

Options:
  --binary PATH         prebuilt formularly executable (default: cargo build)
  --window-binary PATH  prebuilt formularly-window executable
  --arm64 PATH          Apple Silicon executable for a universal binary
  --x64 PATH            Intel executable for a universal binary
  --window-arm64 PATH   Apple Silicon formularly-window executable
  --window-x64 PATH     Intel formularly-window executable
  --arch ARCH           arm64, x86_64 or universal (default: host architecture)
  --output DIR          output directory (default: dist/macos)
  --version VERSION     product version (default: read from the native crate)
  --bundle-id ID        CFBundleIdentifier (default: com.formularly.app)
  --app-name NAME       bundle name without .app (default: Formularly)
  --minimum-system V    LSMinimumSystemVersion (default: 11.0)
  --shell-launcher      use the shell entry point inside the bundle
  --swift-launcher      compile the AppKit entry point with swiftc
  --zip                 also create Formularly-<version>-mac-<arch>.zip
  --dmg                 also create Formularly-<version>-mac-<arch>.dmg
  --dry-run             print the plan and commands without writing files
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
        --binary) need_value "$@"; BINARY="$2"; shift 2 ;;
        --window-binary) need_value "$@"; WINDOW_BINARY="$2"; shift 2 ;;
        --arm64) need_value "$@"; ARM64_BINARY="$2"; shift 2 ;;
        --x64) need_value "$@"; X64_BINARY="$2"; shift 2 ;;
        --window-arm64) need_value "$@"; WINDOW_ARM64_BINARY="$2"; shift 2 ;;
        --window-x64) need_value "$@"; WINDOW_X64_BINARY="$2"; shift 2 ;;
        --arch) need_value "$@"; ARCH="$2"; shift 2 ;;
        --output) need_value "$@"; OUTPUT="$2"; shift 2 ;;
        --version) need_value "$@"; VERSION="$2"; shift 2 ;;
        --bundle-id) need_value "$@"; BUNDLE_ID="$2"; shift 2 ;;
        --app-name) need_value "$@"; APP_NAME="$2"; shift 2 ;;
        --minimum-system) need_value "$@"; MINIMUM_SYSTEM="$2"; shift 2 ;;
        --shell-launcher) LAUNCHER="shell"; shift ;;
        --swift-launcher) LAUNCHER="swift"; shift ;;
        --zip) DO_ZIP=1; shift ;;
        --dmg) DO_DMG=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) printf 'error: unknown option %s\n' "$1" >&2; exit 2 ;;
        *) printf 'error: unexpected argument %s\n' "$1" >&2; exit 2 ;;
    esac
done
if [ $# -gt 0 ]; then
    printf 'error: unexpected argument %s\n' "$1" >&2
    exit 2
fi

REPO="$(formularly_repo_root "$SCRIPT_DIR")" || exit 1
if [ -z "$VERSION" ]; then
    VERSION="$(product_version "$REPO")" || exit 1
fi
validate_version "$VERSION" || exit 1

case "$OUTPUT" in
    "") OUTPUT="$REPO/dist/macos" ;;
    /*) ;;
    *) OUTPUT="$REPO/$OUTPUT" ;;
esac
APP="$OUTPUT/$APP_NAME.app"

if [ -z "$ARCH" ]; then
    case "$(uname -m 2>/dev/null || printf unknown)" in
        arm64|aarch64) ARCH="arm64" ;;
        x86_64|amd64) ARCH="x86_64" ;;
        *) ARCH="$(uname -m)" ;;
    esac
fi
case "$ARCH" in
    arm64|x86_64|universal) ;;
    *) die "unsupported architecture: $ARCH" ;;
esac
if [ -n "$ARM64_BINARY" ] || [ -n "$X64_BINARY" ]; then
    if [ "$ARCH" != "universal" ]; then
        if [ -n "$ARM64_BINARY" ] && [ -n "$X64_BINARY" ]; then
            ARCH="universal"
        else
            die "--arm64 and --x64 are used together with --arch universal"
        fi
    fi
fi

LAUNCHER_KIND="$LAUNCHER"
if [ "$LAUNCHER_KIND" = "auto" ]; then
    if command -v swiftc >/dev/null 2>&1; then
        LAUNCHER_KIND="swift"
    else
        LAUNCHER_KIND="shell"
    fi
fi

UNIVERSAL_TMP=""
UNIVERSAL_WINDOW_TMP=""
cleanup() {
    if [ -n "${UNIVERSAL_TMP:-}" ] && [ -f "$UNIVERSAL_TMP" ]; then
        rm -f "$UNIVERSAL_TMP"
    fi
    if [ -n "${UNIVERSAL_WINDOW_TMP:-}" ] && [ -f "$UNIVERSAL_WINDOW_TMP" ]; then
        rm -f "$UNIVERSAL_WINDOW_TMP"
    fi
}
trap cleanup EXIT

if [ "$DRY_RUN" -eq 1 ]; then
    printf 'Formularly.app build plan\n'
    printf '  bundle: %s\n' "$APP"
    printf '  version: %s\n' "$VERSION"
    printf '  architecture: %s\n' "$ARCH"
    printf '  launcher: %s\n' "$LAUNCHER_KIND"
    if [ -n "$ARM64_BINARY" ] || [ -n "$X64_BINARY" ]; then
        if [ -z "$ARM64_BINARY" ] || [ -z "$X64_BINARY" ]; then
            die "--arch universal needs both --arm64 and --x64"
        fi
        printf '+ lipo -create %s %s -output <universal executable>\n' "$(quote_arg "$ARM64_BINARY")" "$(quote_arg "$X64_BINARY")"
        printf '+ lipo -create <arm64 formularly-window> <x64 formularly-window> -output <universal window host>\n'
        printf '+ install -m 755 <universal window host> %s/Contents/MacOS/formularly-window\n' "$(quote_arg "$APP")"
    elif [ -n "$BINARY" ]; then
        printf '+ install -m 755 %s %s/Contents/MacOS/formularly-bin\n' "$(quote_arg "$BINARY")" "$(quote_arg "$APP")"
        if [ -n "$WINDOW_BINARY" ]; then
            printf '+ install -m 755 %s %s/Contents/MacOS/formularly-window\n' "$(quote_arg "$WINDOW_BINARY")" "$(quote_arg "$APP")"
        else
            printf '+ install -m 755 <formularly-window next to the executable> %s/Contents/MacOS/formularly-window\n' "$(quote_arg "$APP")"
        fi
    elif [ "$ARCH" = "universal" ]; then
        printf '+ cargo build --manifest-path %s --release --target aarch64-apple-darwin -p formularly-cli -p formularly-window\n' "$(quote_arg "$REPO/Cargo.toml")"
        printf '+ cargo build --manifest-path %s --release --target x86_64-apple-darwin -p formularly-cli -p formularly-window\n' "$(quote_arg "$REPO/Cargo.toml")"
        printf '+ lipo -create <arm64 executable> <x64 executable> -output <universal executable>\n'
        printf '+ lipo -create <arm64 formularly-window> <x64 formularly-window> -output <universal formularly-window>\n'
    else
        printf '+ cargo build --manifest-path %s --release -p formularly-cli -p formularly-window\n' "$(quote_arg "$REPO/Cargo.toml")"
    fi
    printf '+ render %s -> %s/Contents/Info.plist\n' "$(quote_arg "$SCRIPT_DIR/Info.plist.in")" "$APP"
    printf '+ copy app, office and data -> %s/Contents/Resources\n' "$APP"
    printf '+ copy generated Office hooks and VBA sources -> %s/Contents/Resources/office/mac\n' "$APP"
    if [ "$LAUNCHER_KIND" = "swift" ]; then
        printf '+ swiftc -O -framework AppKit -o %s/Contents/MacOS/Formularly %s\n' "$APP" "$(quote_arg "$SCRIPT_DIR/launcher/Formularly.swift")"
    else
        printf '+ install -m 755 %s %s/Contents/MacOS/Formularly\n' "$(quote_arg "$SCRIPT_DIR/launcher/Formularly")" "$APP"
    fi
    printf '+ install -m 755 %s %s/Contents/MacOS/formularly-open\n' "$(quote_arg "$SCRIPT_DIR/launcher/formularly-open")" "$APP"
    if [ "$DO_ZIP" -eq 1 ]; then
        printf '+ ditto -c -k --keepParent %s %s\n' "$APP" "$OUTPUT/$APP_NAME-$VERSION-mac-$ARCH.zip"
    fi
    if [ "$DO_DMG" -eq 1 ]; then
        printf '+ hdiutil create -volname %s -srcfolder %s -format UDZO -ov %s\n' \
            "$(quote_arg "$APP_NAME $VERSION")" "$APP" "$OUTPUT/$APP_NAME-$VERSION-mac-$ARCH.dmg"
    fi
    exit 0
fi

WINDOW_BIN=""
if [ -n "$ARM64_BINARY" ] || [ -n "$X64_BINARY" ]; then
    if [ -z "$ARM64_BINARY" ] || [ -z "$X64_BINARY" ]; then
        die "--arch universal needs both --arm64 and --x64"
    fi
    [ -f "$ARM64_BINARY" ] || die "Apple Silicon executable not found: $ARM64_BINARY"
    [ -f "$X64_BINARY" ] || die "Intel executable not found: $X64_BINARY"
    require_tool lipo
    mkdir -p "$OUTPUT"
    UNIVERSAL_TMP="$OUTPUT/.formularly-universal.$$"
    run_cmd lipo -create "$ARM64_BINARY" "$X64_BINARY" -output "$UNIVERSAL_TMP"
    chmod 755 "$UNIVERSAL_TMP"
    BIN="$UNIVERSAL_TMP"
    if [ -n "$WINDOW_ARM64_BINARY" ] || [ -n "$WINDOW_X64_BINARY" ]; then
        if [ -z "$WINDOW_ARM64_BINARY" ] || [ -z "$WINDOW_X64_BINARY" ]; then
            die "--window-arm64 and --window-x64 are used together"
        fi
        [ -f "$WINDOW_ARM64_BINARY" ] || die "Apple Silicon window host not found: $WINDOW_ARM64_BINARY"
        [ -f "$WINDOW_X64_BINARY" ] || die "Intel window host not found: $WINDOW_X64_BINARY"
        UNIVERSAL_WINDOW_TMP="$OUTPUT/.formularly-universal.window.$$"
        run_cmd lipo -create "$WINDOW_ARM64_BINARY" "$WINDOW_X64_BINARY" -output "$UNIVERSAL_WINDOW_TMP"
        chmod 755 "$UNIVERSAL_WINDOW_TMP"
        WINDOW_BIN="$UNIVERSAL_WINDOW_TMP"
    elif [ -d "$REPO/native/crates/formularly-window" ]; then
        target_dir="${CARGO_TARGET_DIR:-$REPO/target}"
        window_arm64="$target_dir/aarch64-apple-darwin/release/formularly-window"
        window_x64="$target_dir/x86_64-apple-darwin/release/formularly-window"
        [ -f "$window_arm64" ] || die "formularly-window executable not found: $window_arm64; pass --window-arm64"
        [ -f "$window_x64" ] || die "formularly-window executable not found: $window_x64; pass --window-x64"
        UNIVERSAL_WINDOW_TMP="$OUTPUT/.formularly-universal.window.$$"
        run_cmd lipo -create "$window_arm64" "$window_x64" -output "$UNIVERSAL_WINDOW_TMP"
        chmod 755 "$UNIVERSAL_WINDOW_TMP"
        WINDOW_BIN="$UNIVERSAL_WINDOW_TMP"
    else
        WINDOW_BIN="$BIN"
    fi
elif [ -n "$BINARY" ]; then
    [ -f "$BINARY" ] || die "executable not found: $BINARY"
    BIN="$BINARY"
    if [ -n "$WINDOW_BINARY" ]; then
        [ -f "$WINDOW_BINARY" ] || die "window host executable not found: $WINDOW_BINARY"
        WINDOW_BIN="$WINDOW_BINARY"
    elif [ -f "$(dirname -- "$BINARY")/formularly-window" ]; then
        WINDOW_BIN="$(dirname -- "$BINARY")/formularly-window"
    elif [ -f "$REPO/target/release/formularly-window" ]; then
        WINDOW_BIN="$REPO/target/release/formularly-window"
    elif [ -d "$REPO/native/crates/formularly-window" ] && command -v cargo >/dev/null 2>&1; then
        run_cmd cargo build --manifest-path "$REPO/Cargo.toml" --release -p formularly-window
        WINDOW_BIN="${CARGO_TARGET_DIR:-$REPO/target}/release/formularly-window"
        [ -f "$WINDOW_BIN" ] || die "cargo did not produce $WINDOW_BIN"
    else
        WINDOW_BIN="$BIN"
    fi
else
    require_tool cargo
    target_dir="${CARGO_TARGET_DIR:-$REPO/target}"
    if [ "$ARCH" = "universal" ]; then
        require_tool lipo
        run_cmd cargo build --manifest-path "$REPO/Cargo.toml" --release --target aarch64-apple-darwin -p formularly-cli -p formularly-window
        run_cmd cargo build --manifest-path "$REPO/Cargo.toml" --release --target x86_64-apple-darwin -p formularly-cli -p formularly-window
        arm64_bin="$target_dir/aarch64-apple-darwin/release/formularly"
        x64_bin="$target_dir/x86_64-apple-darwin/release/formularly"
        [ -f "$arm64_bin" ] || die "cargo did not produce $arm64_bin; install the aarch64-apple-darwin target"
        [ -f "$x64_bin" ] || die "cargo did not produce $x64_bin; install the x86_64-apple-darwin target"
        mkdir -p "$OUTPUT"
        UNIVERSAL_TMP="$OUTPUT/.formularly-universal.$$"
        run_cmd lipo -create "$arm64_bin" "$x64_bin" -output "$UNIVERSAL_TMP"
        chmod 755 "$UNIVERSAL_TMP"
        BIN="$UNIVERSAL_TMP"
        window_arm64="$target_dir/aarch64-apple-darwin/release/formularly-window"
        window_x64="$target_dir/x86_64-apple-darwin/release/formularly-window"
        [ -f "$window_arm64" ] || die "cargo did not produce $window_arm64"
        [ -f "$window_x64" ] || die "cargo did not produce $window_x64"
        UNIVERSAL_WINDOW_TMP="$OUTPUT/.formularly-universal.window.$$"
        run_cmd lipo -create "$window_arm64" "$window_x64" -output "$UNIVERSAL_WINDOW_TMP"
        chmod 755 "$UNIVERSAL_WINDOW_TMP"
        WINDOW_BIN="$UNIVERSAL_WINDOW_TMP"
    else
        run_cmd cargo build --manifest-path "$REPO/Cargo.toml" --release -p formularly-cli -p formularly-window
        BIN="$target_dir/release/formularly"
        [ -f "$BIN" ] || die "cargo did not produce $BIN"
        WINDOW_BIN="$target_dir/release/formularly-window"
        [ -f "$WINDOW_BIN" ] || die "cargo did not produce $WINDOW_BIN"
    fi
fi
[ -n "$WINDOW_BIN" ] && [ -f "$WINDOW_BIN" ] || die "formularly-window executable was not found"

if [ "$LAUNCHER_KIND" = "swift" ]; then
    require_tool swiftc
fi

if [ -e "$APP" ]; then
    rm -rf "$APP"
fi
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

render_plist "$SCRIPT_DIR/Info.plist.in" "$APP/Contents/Info.plist" \
    "$VERSION" "$BUNDLE_ID" "$APP_NAME" "$EXECUTABLE" "$MINIMUM_SYSTEM"
printf 'APPL????' > "$APP/Contents/PkgInfo"

install -m 755 "$BIN" "$APP/Contents/MacOS/formularly-bin"
install -m 755 "$WINDOW_BIN" "$APP/Contents/MacOS/formularly-window"
if [ "$LAUNCHER_KIND" = "swift" ]; then
    run_cmd swiftc -O -framework AppKit -o "$APP/Contents/MacOS/$EXECUTABLE" "$SCRIPT_DIR/launcher/Formularly.swift"
else
    install -m 755 "$SCRIPT_DIR/launcher/Formularly" "$APP/Contents/MacOS/$EXECUTABLE"
fi
install -m 755 "$SCRIPT_DIR/launcher/formularly-open" "$APP/Contents/MacOS/formularly-open"

copy_tree "$REPO/app" "$APP/Contents/Resources/app"
copy_tree "$REPO/office" "$APP/Contents/Resources/office"
copy_tree "$REPO/data" "$APP/Contents/Resources/data"
if [ -d "$REPO/integrations/word-automation/generated" ]; then
    mkdir -p "$APP/Contents/Resources/office/mac"
    copy_tree "$REPO/integrations/word-automation/generated/mac" "$APP/Contents/Resources/office/mac"
    copy_tree "$REPO/integrations/word-automation/generated/vba" "$APP/Contents/Resources/office/mac/vba"
    copy_tree "$REPO/integrations/word-automation/generated/powerpoint-mac" "$APP/Contents/Resources/office/mac/powerpoint-mac"
    install -m 755 "$SCRIPT_DIR/install-office.sh" "$APP/Contents/Resources/office/mac/install-office.sh"
fi

for icon in formularly.icns formularly-eqe.icns; do
    [ -f "$SCRIPT_DIR/$icon" ] || die "icon not found: $SCRIPT_DIR/$icon"
    install -m 644 "$SCRIPT_DIR/$icon" "$APP/Contents/Resources/$icon"
done
for document in LICENSE README.md; do
    if [ -f "$REPO/$document" ]; then
        install -m 644 "$REPO/$document" "$APP/Contents/Resources/$document"
    fi
done

plist_lint "$APP/Contents/Info.plist"
printf '[built] %s\n' "$APP"

if [ "$DO_ZIP" -eq 1 ]; then
    require_tool ditto
    ZIP="$OUTPUT/$APP_NAME-$VERSION-mac-$ARCH.zip"
    rm -f "$ZIP"
    run_cmd ditto -c -k --keepParent "$APP" "$ZIP"
    printf '[zipped] %s\n' "$ZIP"
fi

if [ "$DO_DMG" -eq 1 ]; then
    require_tool hdiutil
    DMG="$OUTPUT/$APP_NAME-$VERSION-mac-$ARCH.dmg"
    run_cmd hdiutil create -volname "$APP_NAME $VERSION" -srcfolder "$APP" -format UDZO -ov "$DMG"
    printf '[dmg] %s\n' "$DMG"
fi
