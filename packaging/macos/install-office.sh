#!/bin/bash
# Install the Formularly hooks for Microsoft Word and PowerPoint on macOS.
#
# Copies the AppleScript/JavaScript hooks into the per-host Application
# Scripts folders and the generated VBA projects into Formularly's Office
# support folder. A ready macro-enabled template or add-in (Formularly.dotm or
# FormularlyPowerPoint.ppam) placed beside the resources is copied into the
# Word Startup / PowerPoint Add-Ins folder as well.
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

APP=""
HOME_DIR="${HOME:-}"
DRY_RUN=0
UNINSTALL=0

usage() {
    cat <<'USAGE'
Install the Formularly hooks for Word and PowerPoint on macOS.

Usage: install-office.sh [options]

Options:
  --app PATH     application bundle (default: /Applications/Formularly.app,
                 or ~/Applications/Formularly.app when only that exists)
  --home DIR     user home to install into (default: $HOME)
  --uninstall    remove the installed hooks and VBA project files
  --dry-run      print the commands without writing files
  -h, --help     show this help

The script installs:
  ~/Library/Application Scripts/com.microsoft.Word/        AppleScript + clipboard helper
  ~/Library/Application Scripts/com.microsoft.Powerpoint/  AppleScript + clipboard helper
  ~/Library/Application Support/Formularly/Office/         VBA project sources
  ~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word/
  ~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Add-Ins.localized/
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
        --app) need_value "$@"; APP="$2"; shift 2 ;;
        --home) need_value "$@"; HOME_DIR="$2"; shift 2 ;;
        --uninstall) UNINSTALL=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) printf 'error: unknown option %s\n' "$1" >&2; exit 2 ;;
        *) printf 'error: unexpected argument %s\n' "$1" >&2; exit 2 ;;
    esac
done

if [ -z "$APP" ]; then
    if [ -d "/Applications/Formularly.app" ]; then
        APP="/Applications/Formularly.app"
    elif [ -d "$HOME_DIR/Applications/Formularly.app" ]; then
        APP="$HOME_DIR/Applications/Formularly.app"
    else
        APP="/Applications/Formularly.app"
    fi
fi

RESOURCES="$APP/Contents/Resources/office/mac"
WORD_SCRIPTS="$HOME_DIR/Library/Application Scripts/com.microsoft.Word"
POWERPOINT_SCRIPTS="$HOME_DIR/Library/Application Scripts/com.microsoft.Powerpoint"
SUPPORT="$HOME_DIR/Library/Application Support/Formularly/Office"
WORD_STARTUP="$HOME_DIR/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word"
POWERPOINT_ADDINS="$HOME_DIR/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Add-Ins.localized"

if [ "$UNINSTALL" -eq 1 ]; then
    for path in \
        "$WORD_SCRIPTS/FormularlyWord.applescript" \
        "$WORD_SCRIPTS/FormularlyClipboard.js" \
        "$POWERPOINT_SCRIPTS/FormularlyPowerPoint.applescript" \
        "$POWERPOINT_SCRIPTS/FormularlyClipboard.js"
    do
        if [ "$DRY_RUN" -eq 1 ]; then
            printf '+ rm -f %s\n' "$(quote_arg "$path")"
        else
            rm -f "$path"
        fi
    done
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '+ rm -rf %s\n' "$(quote_arg "$SUPPORT")"
    else
        rm -rf "$SUPPORT"
    fi
    printf '[uninstalled] Formularly Office hooks\n'
    exit 0
fi

if [ ! -d "$RESOURCES" ]; then
    if [ "$DRY_RUN" -eq 0 ]; then
        die "Office resources not found at $RESOURCES; build Formularly.app first"
    fi
fi

copy_file() {
    src="$1"
    dst_dir="$2"
    dst_name="${3:-$(basename "$src")}"
    dst="$dst_dir/$dst_name"
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '+ install -m 644 %s %s\n' "$(quote_arg "$src")" "$(quote_arg "$dst")"
    else
        [ -f "$src" ] || die "missing Office resource: $src"
        mkdir -p "$dst_dir"
        install -m 644 "$src" "$dst"
    fi
}

copy_tree_files() {
    src_dir="$1"
    dst_dir="$2"
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '+ mkdir -p %s\n' "$(quote_arg "$dst_dir")"
        printf '+ cp %s/* %s/\n' "$(quote_arg "$src_dir")" "$(quote_arg "$dst_dir")"
        return
    fi
    [ -d "$src_dir" ] || die "missing Office resource folder: $src_dir"
    mkdir -p "$dst_dir"
    cp "$src_dir"/* "$dst_dir"/
    chmod 644 "$dst_dir"/*
}

copy_file "$RESOURCES/FormularlyWord.applescript" "$WORD_SCRIPTS"
copy_file "$RESOURCES/FormularlyClipboard.js" "$WORD_SCRIPTS"
copy_file "$RESOURCES/FormularlyPowerPoint.applescript" "$POWERPOINT_SCRIPTS"
copy_file "$RESOURCES/FormularlyClipboard.js" "$POWERPOINT_SCRIPTS"
copy_tree_files "$RESOURCES/vba" "$SUPPORT/Word"
copy_tree_files "$RESOURCES/powerpoint-mac" "$SUPPORT/PowerPoint"

if [ -f "$RESOURCES/vba/Formularly.dotm" ]; then
    copy_file "$RESOURCES/vba/Formularly.dotm" "$WORD_STARTUP"
else
    printf 'Word template: import the VBA modules from %s/Word into Word, save as Formularly.dotm, and place it in %s\n' "$(quote_arg "$SUPPORT")" "$(quote_arg "$WORD_STARTUP")"
fi
if [ -f "$RESOURCES/powerpoint-mac/FormularlyPowerPoint.ppam" ]; then
    copy_file "$RESOURCES/powerpoint-mac/FormularlyPowerPoint.ppam" "$POWERPOINT_ADDINS"
else
    printf 'PowerPoint add-in: import the VBA modules from %s/PowerPoint into PowerPoint, save as FormularlyPowerPoint.ppam, and load it from Tools > PowerPoint Add-ins\n' "$(quote_arg "$SUPPORT")"
fi
printf '[installed] Formularly Office hooks\n'
