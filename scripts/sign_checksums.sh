#!/usr/bin/env bash
# Sign or verify SHA256SUMS / SHA512SUMS files with OpenPGP (gpg) and/or
# minisign detached signatures.
#
# Usage: sign_checksums.sh [options] DIST [DIST ...]
#
# Options:
#   --gpg-key KEYID        OpenPGP key used for signing (env FORMULARLY_GPG_KEY);
#                          when omitted gpg uses the default secret key
#   --gpg-homedir DIR      GnuPG home directory
#   --minisign-key FILE    minisign secret key used for signing (env FORMULARLY_MINISIGN_KEY)
#   --minisign-pub FILE    minisign public key used for verification (env FORMULARLY_MINISIGN_PUB)
#   --gpg PATH             gpg executable (default: gpg)
#   --minisign PATH        minisign executable (default: minisign)
#   --no-gpg               do not use OpenPGP
#   --no-minisign          do not use minisign
#   --verify               verify existing signatures instead of creating them
#   -h, --help             show this help
#
# Signing writes <checksum-file>.asc and/or <checksum-file>.minisig beside each
# checksum file.  Verification checks every signature file that exists.
set -euo pipefail

GPG_KEY="${FORMULARLY_GPG_KEY:-}"
GPG_HOME=""
MINISIGN_KEY="${FORMULARLY_MINISIGN_KEY:-}"
MINISIGN_PUB="${FORMULARLY_MINISIGN_PUB:-}"
GPG_BIN="gpg"
MINISIGN_BIN="minisign"
USE_GPG=1
USE_MINISIGN=1
VERIFY=0
DIRS=()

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
        --gpg-key) need_value "$@"; GPG_KEY="$2"; shift 2 ;;
        --gpg-homedir) need_value "$@"; GPG_HOME="$2"; shift 2 ;;
        --minisign-key) need_value "$@"; MINISIGN_KEY="$2"; shift 2 ;;
        --minisign-pub) need_value "$@"; MINISIGN_PUB="$2"; shift 2 ;;
        --gpg) need_value "$@"; GPG_BIN="$2"; shift 2 ;;
        --minisign) need_value "$@"; MINISIGN_BIN="$2"; shift 2 ;;
        --no-gpg) USE_GPG=0; shift ;;
        --no-minisign) USE_MINISIGN=0; shift ;;
        --verify) VERIFY=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; while [ $# -gt 0 ]; do DIRS+=("$1"); shift; done ;;
        -*) echo "error: unknown option $1" >&2; exit 2 ;;
        *) DIRS+=("$1"); shift ;;
    esac
done

if [ "${#DIRS[@]}" -eq 0 ]; then
    echo "error: at least one release directory is required" >&2
    usage >&2
    exit 2
fi

if [ "$VERIFY" -eq 0 ] && [ "$USE_MINISIGN" -eq 1 ] && [ -z "$MINISIGN_KEY" ]; then
    # Minisign is opt-in: it is used for signing only when a secret key is given.
    USE_MINISIGN=0
fi

if [ "$USE_GPG" -eq 0 ] && [ "$USE_MINISIGN" -eq 0 ]; then
    echo "error: both signing methods are disabled" >&2
    exit 2
fi

if [ "$VERIFY" -eq 0 ]; then
    if [ "$USE_GPG" -eq 1 ] && ! command -v "$GPG_BIN" >/dev/null 2>&1; then
        echo "error: gpg was not found; install GnuPG or pass --no-gpg" >&2
        exit 1
    fi
    if [ "$USE_MINISIGN" -eq 1 ] && ! command -v "$MINISIGN_BIN" >/dev/null 2>&1; then
        echo "error: minisign was not found; install minisign or pass --no-minisign" >&2
        exit 1
    fi
fi

sign_file() {
    local file="$1"
    local signed_any=0
    if [ "$USE_GPG" -eq 1 ]; then
        local gpg_args=(--batch --yes --armor --detach-sign --output "${file}.asc")
        if [ -n "$GPG_HOME" ]; then
            gpg_args+=(--homedir "$GPG_HOME")
        fi
        if [ -n "$GPG_KEY" ]; then
            gpg_args+=(--local-user "$GPG_KEY")
        fi
        gpg_args+=("$file")
        "$GPG_BIN" "${gpg_args[@]}"
        echo "[signed] ${file}.asc"
        signed_any=1
    fi
    if [ "$USE_MINISIGN" -eq 1 ]; then
        "$MINISIGN_BIN" -S -s "$MINISIGN_KEY" -m "$file" -x "${file}.minisig"
        echo "[signed] ${file}.minisig"
        signed_any=1
    fi
    if [ "$signed_any" -eq 0 ]; then
        echo "error: nothing was signed for $file" >&2
        return 1
    fi
}

verify_file() {
    local file="$1"
    local checked=0
    if [ -f "${file}.asc" ]; then
        if ! command -v "$GPG_BIN" >/dev/null 2>&1; then
            echo "error: gpg is required to verify ${file}.asc" >&2
            return 1
        fi
        local args=(--batch --verify "${file}.asc" "$file")
        if [ -n "$GPG_HOME" ]; then
            args=(--homedir "$GPG_HOME" "${args[@]}")
        fi
        if ! "$GPG_BIN" "${args[@]}" >/dev/null 2>&1; then
            echo "error: OpenPGP signature verification failed for $file" >&2
            return 1
        fi
        echo "[verified] ${file}.asc"
        checked=$((checked + 1))
    fi
    if [ -f "${file}.minisig" ]; then
        if ! command -v "$MINISIGN_BIN" >/dev/null 2>&1; then
            echo "error: minisign is required to verify ${file}.minisig" >&2
            return 1
        fi
        if [ -z "$MINISIGN_PUB" ]; then
            echo "error: --minisign-pub or FORMULARLY_MINISIGN_PUB is required to verify ${file}.minisig" >&2
            return 1
        fi
        if ! "$MINISIGN_BIN" -V -m "$file" -x "${file}.minisig" -p "$MINISIGN_PUB" >/dev/null 2>&1; then
            echo "error: minisign signature verification failed for $file" >&2
            return 1
        fi
        echo "[verified] ${file}.minisig"
        checked=$((checked + 1))
    fi
    if [ "$checked" -eq 0 ]; then
        echo "error: no signature files found for $file" >&2
        return 1
    fi
}

processed=0
for dir in "${DIRS[@]}"; do
    if [ ! -d "$dir" ]; then
        echo "error: release directory not found: $dir" >&2
        exit 1
    fi
    found=0
    for name in SHA256SUMS SHA512SUMS; do
        file="$dir/$name"
        if [ ! -f "$file" ]; then
            continue
        fi
        found=1
        processed=$((processed + 1))
        if [ "$VERIFY" -eq 1 ]; then
            verify_file "$file"
        else
            sign_file "$file"
        fi
    done
    if [ "$found" -eq 0 ]; then
        echo "error: no SHA256SUMS or SHA512SUMS in $dir; run formularly_release.py checksums first" >&2
        exit 1
    fi
done

if [ "$VERIFY" -eq 1 ]; then
    echo "Verified $processed checksum file(s)."
else
    echo "Signed $processed checksum file(s)."
fi
