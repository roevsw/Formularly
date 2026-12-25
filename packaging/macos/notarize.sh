#!/bin/bash
# Submit a signed Formularly artifact to the Apple notary service and staple
# the ticket. A .app bundle is wrapped in a temporary zip for submission and
# then stapled; .dmg and .pkg artifacts are submitted directly.
#
# Environment:
#   FORMULARLY_NOTARY_PROFILE  notarytool keychain profile
# or
#   FORMULARLY_NOTARY_KEY_PATH App Store Connect API key (.p8)
#   FORMULARLY_NOTARY_KEY_ID   API key identifier
#   FORMULARLY_NOTARY_ISSUER   API issuer identifier
set -euo pipefail
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

PROFILE="${FORMULARLY_NOTARY_PROFILE:-}"
KEY_PATH="${FORMULARLY_NOTARY_KEY_PATH:-}"
KEY_ID="${FORMULARLY_NOTARY_KEY_ID:-}"
ISSUER="${FORMULARLY_NOTARY_ISSUER:-}"
DO_STAPLE=1
DRY_RUN=0

usage() {
    cat <<'USAGE'
Notarize a signed Formularly artifact, then staple and validate the ticket.

Usage: notarize.sh [options] ARTIFACT

Options:
  --profile NAME        notarytool keychain profile
                        (default: FORMULARLY_NOTARY_PROFILE)
  --key PATH            App Store Connect API key file (.p8)
                        (default: FORMULARLY_NOTARY_KEY_PATH)
  --key-id ID           API key identifier (default: FORMULARLY_NOTARY_KEY_ID)
  --issuer ID           API issuer identifier (default: FORMULARLY_NOTARY_ISSUER)
  --no-staple           submit only; do not run the stapler scripts
  --dry-run             print the commands without running them
  -h, --help            show this help

ARTIFACT is a signed .app, .dmg, .pkg or .zip file. Zip archives cannot be
stapled; staple the .app, .dmg or .pkg that was submitted.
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
        --profile) need_value "$@"; PROFILE="$2"; shift 2 ;;
        --key) need_value "$@"; KEY_PATH="$2"; shift 2 ;;
        --key-id) need_value "$@"; KEY_ID="$2"; shift 2 ;;
        --issuer) need_value "$@"; ISSUER="$2"; shift 2 ;;
        --no-staple) DO_STAPLE=0; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) printf 'error: unknown option %s\n' "$1" >&2; exit 2 ;;
        *) break ;;
    esac
done

if [ $# -ne 1 ]; then
    printf 'error: one artifact path is required\n' >&2
    usage >&2
    exit 2
fi
ARTIFACT="$1"
[ -e "$ARTIFACT" ] || die "artifact not found: $ARTIFACT"
case "$ARTIFACT" in
    *.app|*.dmg|*.pkg|*.zip) ;;
    *) die "expected .app, .dmg, .pkg or .zip: $ARTIFACT" ;;
esac

if [ -z "$PROFILE" ]; then
    if [ -z "$KEY_PATH" ] || [ -z "$KEY_ID" ] || [ -z "$ISSUER" ]; then
        printf 'error: set --profile or FORMULARLY_NOTARY_PROFILE, or set --key, --key-id and --issuer\n' >&2
        exit 2
    fi
    [ -f "$KEY_PATH" ] || die "notary key not found: $KEY_PATH"
fi
require_tool xcrun

workdir=""
cleanup() {
    if [ -n "${workdir:-}" ] && [ -d "$workdir" ]; then
        rm -rf "$workdir"
    fi
}
trap cleanup EXIT

submit="$ARTIFACT"
case "$ARTIFACT" in
    *.app)
        require_tool ditto
        if [ "$DRY_RUN" -eq 1 ]; then
            submit="${TMPDIR:-/tmp}/$(basename -- "${ARTIFACT%.app}").zip"
            run_cmd ditto -c -k --keepParent "$ARTIFACT" "$submit"
        else
            workdir="$(mktemp -d "${TMPDIR:-/tmp}/formularly-notarize.XXXXXX")"
            submit="$workdir/$(basename -- "${ARTIFACT%.app}").zip"
            ditto -c -k --keepParent "$ARTIFACT" "$submit"
        fi
        ;;
esac

if [ -n "$PROFILE" ]; then
    run_cmd xcrun notarytool submit "$submit" --keychain-profile "$PROFILE" --wait
else
    run_cmd xcrun notarytool submit "$submit" --key "$KEY_PATH" --key-id "$KEY_ID" --issuer "$ISSUER" --wait
fi

if [ "$DO_STAPLE" -eq 1 ]; then
    case "$ARTIFACT" in
        *.zip)
            printf 'note: zip archives cannot be stapled; staple the .app, .dmg or .pkg instead\n' >&2
            ;;
        *)
            if [ "$DRY_RUN" -eq 1 ]; then
                "$SCRIPT_DIR/staple.sh" --dry-run "$ARTIFACT"
            else
                "$SCRIPT_DIR/staple.sh" "$ARTIFACT"
            fi
            ;;
    esac
fi
printf '[notarized] %s\n' "$ARTIFACT"
