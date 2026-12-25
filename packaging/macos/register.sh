#!/bin/bash
# Register or unregister Formularly.app with LaunchServices so macOS routes
# formularly:// links and .eqe/.fqeq documents to the application.
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

APP=""
UNREGISTER=0
DRY_RUN=0
LSREGISTER="${FORMULARLY_LSREGISTER:-/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister}"

usage() {
    cat <<'USAGE'
Register Formularly.app with LaunchServices.

Usage: register.sh [options]

Options:
  --app PATH     application bundle (default: /Applications/Formularly.app,
                 or ~/Applications/Formularly.app when only that exists)
  --unregister   remove the bundle from LaunchServices
  --dry-run      print the commands without running them
  -h, --help     show this help

The bundle's Info.plist declares the formularly:// URL scheme and the
com.formularly.equation document type (.eqe, .fqeq).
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
        --unregister) UNREGISTER=1; shift ;;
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
    elif [ -d "$HOME/Applications/Formularly.app" ]; then
        APP="$HOME/Applications/Formularly.app"
    else
        APP="/Applications/Formularly.app"
    fi
fi

PLIST="$APP/Contents/Info.plist"
[ -f "$PLIST" ] || die "Info.plist not found at $PLIST"
if [ -x /usr/bin/plutil ]; then
    run_cmd /usr/bin/plutil -lint "$PLIST"
fi
if [ ! -x "$LSREGISTER" ] && [ "$DRY_RUN" -eq 0 ]; then
    die "lsregister was not found; run this command on macOS"
fi

if [ "$UNREGISTER" -eq 1 ]; then
    run_cmd "$LSREGISTER" -u "$APP"
    printf '[unregistered] %s\n' "$APP"
else
    run_cmd "$LSREGISTER" -f "$APP"
    printf '[registered] %s\n' "$APP"
fi
printf 'URL scheme: formularly://  Document type: com.formularly.equation (.eqe, .fqeq)\n'
