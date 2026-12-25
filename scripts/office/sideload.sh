#!/bin/sh
# Install or remove the Formularly add-in manifests for Word and PowerPoint.
#
# On macOS the manifests are copied into the per-application "wef" folder that
# Office on Mac reads at startup:
#   ~/Library/Containers/com.microsoft.Word/Data/Documents/wef
#   ~/Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef
# On Linux and other systems there is no desktop Office; the manifests are
# staged in a data folder so they can be uploaded in Word or PowerPoint for the
# web (Home > Add-ins > More Settings > Upload My Add-in).
#
# Usage: sideload.sh install|uninstall|status [--app word|powerpoint|both]
#                   [--repo DIR] [--stage-dir DIR]
set -eu

ACTION="status"
APP="both"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd -P)
STAGE_DIR=""

usage() {
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
    case "$1" in
        install|uninstall|status)
            ACTION="$1"; shift ;;
        --app)
            [ $# -ge 2 ] || { echo "sideload.sh: --app needs a value" >&2; exit 2; }
            APP="$2"; shift 2 ;;
        --repo)
            [ $# -ge 2 ] || { echo "sideload.sh: --repo needs a value" >&2; exit 2; }
            REPO_ROOT="$2"; shift 2 ;;
        --stage-dir)
            [ $# -ge 2 ] || { echo "sideload.sh: --stage-dir needs a value" >&2; exit 2; }
            STAGE_DIR="$2"; shift 2 ;;
        -h|--help)
            usage; exit 0 ;;
        *)
            echo "sideload.sh: unknown argument: $1" >&2; usage >&2; exit 2 ;;
    esac
done

case "$APP" in
    word|powerpoint|both) ;;
    *) echo "sideload.sh: --app must be word, powerpoint or both" >&2; exit 2 ;;
esac

manifest_path() {
    case "$1" in
        word) printf '%s/office/word-addin/manifest.xml' "$REPO_ROOT" ;;
        powerpoint) printf '%s/office/powerpoint-addin/manifest.xml' "$REPO_ROOT" ;;
    esac
}

manifest_id() {
    sed -n 's/.*<Id>\([^<]*\)<\/Id>.*/\1/p' "$1" | head -n 1 | tr -d '[:space:]'
}

wef_dir() {
    case "$1" in
        word) printf '%s/Library/Containers/com.microsoft.Word/Data/Documents/wef' "$HOME" ;;
        powerpoint) printf '%s/Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef' "$HOME" ;;
    esac
}

apps() {
    case "$APP" in
        both) echo word powerpoint ;;
        *) echo "$APP" ;;
    esac
}

if [ "$(uname -s)" = "Darwin" ]; then
    MODE="macos"
    STAGE_DIR=${STAGE_DIR:-"$HOME/Library/Application Support/Formularly/office-addins"}
else
    MODE="staging"
    if [ -z "$STAGE_DIR" ]; then
        data_home=${XDG_DATA_HOME:-"$HOME/.local/share"}
        STAGE_DIR="$data_home/formularly/office-addins"
    fi
fi

status_code=0
for name in $(apps); do
    manifest=$(manifest_path "$name")
    if [ ! -f "$manifest" ]; then
        echo "[FAIL] $name: manifest not found: $manifest"
        status_code=1
        continue
    fi
    id=$(manifest_id "$manifest")
    if [ -z "$id" ]; then
        echo "[FAIL] $name: no <Id> in $manifest"
        status_code=1
        continue
    fi
    if [ "$MODE" = "macos" ]; then
        target_dir=$(wef_dir "$name")
        installed=""
        for candidate in "$target_dir/$id".*; do
            if [ -e "$candidate" ]; then installed="$candidate"; break; fi
        done
        case "$ACTION" in
            install)
                mkdir -p "$target_dir"
                cp "$manifest" "$target_dir/$id.manifest.xml"
                echo "[OK] $name: copied manifest $id to $target_dir/$id.manifest.xml" ;;
            uninstall)
                removed=0
                for candidate in "$target_dir/$id".*; do
                    if [ -e "$candidate" ]; then rm -f "$candidate"; removed=1; fi
                done
                if [ "$removed" -eq 1 ]; then
                    echo "[OK] $name: removed sideloaded manifest $id from $target_dir"
                else
                    echo "[OK] $name: no sideloaded manifest $id in $target_dir"
                fi ;;
            status)
                if [ -n "$installed" ]; then
                    echo "[OK] $name: installed ($installed)"
                else
                    echo "[MISSING] $name: manifest $id is not in $target_dir"
                    status_code=1
                fi ;;
        esac
    else
        target="$STAGE_DIR/$name-manifest.xml"
        case "$ACTION" in
            install)
                mkdir -p "$STAGE_DIR"
                cp "$manifest" "$target"
                echo "[OK] $name: staged manifest $id at $target" ;;
            uninstall)
                if [ -f "$target" ]; then rm -f "$target"; echo "[OK] $name: removed $target"; else echo "[OK] $name: nothing staged at $target"; fi ;;
            status)
                if [ -f "$target" ]; then
                    echo "[OK] $name: staged ($target)"
                else
                    echo "[MISSING] $name: manifest $id is not staged at $target"
                    status_code=1
                fi ;;
        esac
    fi
done

if [ "$ACTION" = "install" ]; then
    if [ "$MODE" = "macos" ]; then
        echo "Quit and reopen Word/PowerPoint. The add-in appears under Home > Add-ins."
        echo "If the ribbon does not change, clear the Office cache:"
        echo "  rm -rf \"\$HOME/Library/Containers/com.Microsoft.OsfWebHost/Data\"/*"
        echo "  rm -rf \"\$HOME/Library/Containers/com.microsoft.Word/Data/Documents/wef\"/*"
        echo "  rm -rf \"\$HOME/Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef\"/*"
    else
        echo "Desktop Office is not available on this system. Upload the manifests in the browser:"
        echo "  Word:       https://www.office.com/ -> Home > Add-ins > More Settings > Upload My Add-in"
        echo "  PowerPoint: open a presentation -> Home > Add-ins > More Settings > Upload My Add-in"
        echo "  Word manifest:       $STAGE_DIR/word-manifest.xml"
        echo "  PowerPoint manifest: $STAGE_DIR/powerpoint-manifest.xml"
    fi
    echo "The HTTPS certificate must be trusted in the browser first: python3 scripts/office/office_cert.py trust"
fi
if [ "$ACTION" = "uninstall" ] && [ "$MODE" = "macos" ]; then
    echo "Quit and reopen Word/PowerPoint so the add-in is unloaded."
fi
exit "$status_code"
