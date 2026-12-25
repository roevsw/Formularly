#!/bin/bash
# Staple a notarization ticket to a signed Formularly .app, .dmg or .pkg and
# validate it. With --verify only the existing ticket is validated.
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

VERIFY_ONLY=0
DRY_RUN=0

usage() {
    cat <<'USAGE'
Staple and validate a notarization ticket.

Usage: staple.sh [options] ARTIFACT

Options:
  --verify      validate the existing ticket without stapling
  --dry-run     print the commands without running them
  -h, --help    show this help

ARTIFACT is a signed .app, .dmg or .pkg.
USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --verify) VERIFY_ONLY=1; shift ;;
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
    *.app|*.dmg|*.pkg) ;;
    *) die "expected .app, .dmg or .pkg: $ARTIFACT" ;;
esac
require_tool xcrun

if [ "$VERIFY_ONLY" -eq 0 ]; then
    run_cmd xcrun stapler staple "$ARTIFACT"
    run_cmd xcrun stapler validate "$ARTIFACT"
    printf '[stapled] %s\n' "$ARTIFACT"
else
    run_cmd xcrun stapler validate "$ARTIFACT"
    printf '[validated] %s\n' "$ARTIFACT"
fi
