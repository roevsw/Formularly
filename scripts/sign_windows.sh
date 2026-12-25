#!/usr/bin/env bash
# Sign Windows PE files (installers, executables, DLLs) with an Authenticode
# signature using osslsigncode.  Works on Linux and macOS; on Windows use
# sign_windows.ps1 with signtool instead.
#
# Usage: sign_windows.sh [options] FILE [FILE ...]
#
# Options:
#   --pfx FILE             PKCS#12 bundle containing the signing key and certificate
#   --password PASS        password for --pfx (prefer --password-env)
#   --password-env VAR     read the PKCS#12 password from environment variable VAR
#   --cert FILE            PEM certificate (use together with --key)
#   --key FILE             PEM private key (use together with --cert)
#   --timestamp URL        RFC 3161 timestamp URL (default: http://timestamp.digicert.com)
#   --no-timestamp         leave the signature without a timestamp
#   --desc TEXT            program description embedded in the signature
#   --url URL              program URL embedded in the signature
#   --ca-file FILE         CA bundle used by --verify-only / post-sign verification
#   --osslsigncode PATH    path to osslsigncode (default: $FORMULARLY_OSSLSIGNCODE or PATH)
#   --verify-only          verify existing signatures without signing
#   --no-verify            skip verification after signing
#   -h, --help             show this help
set -euo pipefail

TIMESTAMP_URL="http://timestamp.digicert.com"
USE_TIMESTAMP=1
DESCRIPTION="Formularly"
PROGRAM_URL=""
PFX=""
PASSWORD=""
PASSWORD_ENV=""
CERT=""
KEY=""
CA_FILE=""
OSSLSIGNCODE="${FORMULARLY_OSSLSIGNCODE:-}"
VERIFY_ONLY=0
VERIFY_AFTER=1
FILES=()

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
        --pfx) need_value "$@"; PFX="$2"; shift 2 ;;
        --password) need_value "$@"; PASSWORD="$2"; shift 2 ;;
        --password-env) need_value "$@"; PASSWORD_ENV="$2"; shift 2 ;;
        --cert) need_value "$@"; CERT="$2"; shift 2 ;;
        --key) need_value "$@"; KEY="$2"; shift 2 ;;
        --timestamp) need_value "$@"; TIMESTAMP_URL="$2"; shift 2 ;;
        --no-timestamp) USE_TIMESTAMP=0; shift ;;
        --desc) need_value "$@"; DESCRIPTION="$2"; shift 2 ;;
        --url) need_value "$@"; PROGRAM_URL="$2"; shift 2 ;;
        --ca-file) need_value "$@"; CA_FILE="$2"; shift 2 ;;
        --osslsigncode) need_value "$@"; OSSLSIGNCODE="$2"; shift 2 ;;
        --verify-only) VERIFY_ONLY=1; shift ;;
        --no-verify) VERIFY_AFTER=0; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; while [ $# -gt 0 ]; do FILES+=("$1"); shift; done ;;
        -*) echo "error: unknown option $1" >&2; exit 2 ;;
        *) FILES+=("$1"); shift ;;
    esac
done

if [ "${#FILES[@]}" -eq 0 ]; then
    echo "error: at least one file is required" >&2
    usage >&2
    exit 2
fi

resolve_tool() {
    if [ -n "$OSSLSIGNCODE" ]; then
        if [ -x "$OSSLSIGNCODE" ]; then
            printf '%s\n' "$OSSLSIGNCODE"
            return 0
        fi
        if command -v "$OSSLSIGNCODE" >/dev/null 2>&1; then
            command -v "$OSSLSIGNCODE"
            return 0
        fi
        echo "error: osslsigncode not found at $OSSLSIGNCODE" >&2
        return 1
    fi
    if command -v osslsigncode >/dev/null 2>&1; then
        command -v osslsigncode
        return 0
    fi
    echo "error: osslsigncode was not found; install it (for example: apt install osslsigncode, brew install osslsigncode) or pass --osslsigncode" >&2
    return 1
}

TOOL="$(resolve_tool)"

for file in "${FILES[@]}"; do
    if [ ! -f "$file" ]; then
        echo "error: file not found: $file" >&2
        exit 1
    fi
done

if [ "$VERIFY_ONLY" -eq 0 ]; then
    if [ -n "$PFX" ]; then
        if [ ! -f "$PFX" ]; then
            echo "error: PKCS#12 bundle not found: $PFX" >&2
            exit 1
        fi
        if [ -n "$PASSWORD_ENV" ]; then
            case "$PASSWORD_ENV" in
                *[!A-Za-z0-9_]*|'') echo "error: invalid environment variable name: $PASSWORD_ENV" >&2; exit 2 ;;
            esac
            if ! command -v printenv >/dev/null 2>&1; then
                echo "error: printenv is required to read $PASSWORD_ENV" >&2
                exit 1
            fi
            PASSWORD="$(printenv "$PASSWORD_ENV" || true)"
            if [ -z "$PASSWORD" ]; then
                echo "error: environment variable $PASSWORD_ENV is empty or unset" >&2
                exit 1
            fi
        fi
        if [ -z "$CERT" ] && [ -z "$KEY" ] && [ -z "$PASSWORD" ] && [ -z "$PASSWORD_ENV" ]; then
            # An unencrypted PKCS#12 bundle is valid; osslsigncode accepts it without -pass.
            :
        fi
    elif [ -n "$CERT" ] && [ -n "$KEY" ]; then
        if [ ! -f "$CERT" ] || [ ! -f "$KEY" ]; then
            echo "error: certificate or key file not found" >&2
            exit 1
        fi
    else
        echo "error: provide --pfx, or --cert together with --key" >&2
        exit 2
    fi
fi

sign_one() {
    local file="$1"
    local workdir
    workdir="$(mktemp -d "${TMPDIR:-/tmp}/formularly-sign.XXXXXX")"
    local out
    out="$workdir/$(basename "$file")"
    local args=(sign -in "$file" -out "$out" -h sha256 -n "$DESCRIPTION")
    if [ -n "$PROGRAM_URL" ]; then
        args+=(-i "$PROGRAM_URL")
    fi
    if [ -n "$PFX" ]; then
        args+=(-pkcs12 "$PFX")
        if [ -n "$PASSWORD" ]; then
            args+=(-pass "$PASSWORD")
        fi
    else
        args+=(-certs "$CERT" -key "$KEY")
    fi
    if [ "$USE_TIMESTAMP" -eq 1 ] && [ -n "$TIMESTAMP_URL" ]; then
        args+=(-ts "$TIMESTAMP_URL")
    fi
    local output
    if ! output="$("$TOOL" "${args[@]}" 2>&1)"; then
        rm -rf "$workdir"
        echo "error: signing failed for $file" >&2
        printf '%s\n' "$output" >&2
        return 1
    fi
    cat "$out" > "$file"
    rm -rf "$workdir"
    echo "[signed] $file"
}

verify_one() {
    local file="$1"
    local args=(verify -in "$file")
    if [ -n "$CA_FILE" ]; then
        args+=(-CAfile "$CA_FILE")
    fi
    local output
    if ! output="$("$TOOL" "${args[@]}" 2>&1)"; then
        echo "error: signature verification failed for $file" >&2
        printf '%s\n' "$output" >&2
        return 1
    fi
    if ! printf '%s\n' "$output" | grep -q "Signature verification: ok"; then
        echo "error: signature verification failed for $file" >&2
        printf '%s\n' "$output" >&2
        return 1
    fi
    echo "[verified] $file"
}

for file in "${FILES[@]}"; do
    if [ "$VERIFY_ONLY" -eq 0 ]; then
        sign_one "$file"
        if [ "$VERIFY_AFTER" -eq 1 ]; then
            verify_one "$file"
        fi
    else
        verify_one "$file"
    fi
done

echo "Processed ${#FILES[@]} file(s)."
