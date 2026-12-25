#!/bin/bash
# Verify a signed Formularly artifact: code signature, Gatekeeper assessment
# and, when requested, the stapled notarization ticket.
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

STAPLED=0
DRY_RUN=0

usage() {
    cat <<'USAGE'
Verify the signature and Gatekeeper status of a Formularly artifact.

Usage: verify.sh [options] ARTIFACT

Options:
  --stapled   also validate the stapled notarization ticket
  --dry-run   print the commands without running them
  -h, --help  show this help

ARTIFACT is a .app bundle, .dmg disk image or .pkg installer.
USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --stapled) STAPLED=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) printf 'error: unknown option %s\n' "$1" >&2; exit 2 ;;
        *) break ;;
    esac
done

if [ $# -ne 1 ]; then
    printf 'error: one .app, .dmg or .pkg path is required\n' >&2
    usage >&2
    exit 2
fi
ARTIFACT="$1"
[ -e "$ARTIFACT" ] || die "artifact not found: $ARTIFACT"

case "$ARTIFACT" in
    *.app)
        require_tool codesign
        require_tool spctl
        run_cmd codesign --verify --deep --strict --verbose=2 -- "$ARTIFACT"
        run_cmd spctl -a -vvv -t exec "$ARTIFACT"
        ;;
    *.dmg)
        require_tool codesign
        require_tool spctl
        run_cmd codesign --verify --verbose=2 -- "$ARTIFACT"
        run_cmd spctl -a -vvv -t open --context context:primary-signature "$ARTIFACT"
        ;;
    *.pkg)
        require_tool pkgutil
        run_cmd pkgutil --check-signature "$ARTIFACT"
        ;;
    *)
        die "expected .app, .dmg or .pkg: $ARTIFACT"
        ;;
esac

if [ "$STAPLED" -eq 1 ]; then
    require_tool xcrun
    run_cmd xcrun stapler validate "$ARTIFACT"
fi
printf '[verified] %s\n' "$ARTIFACT"
