#!/usr/bin/env bash
# Compile-check the native workspace for a Windows target from this host.
#
# Usage: scripts/windows/check-target.sh [TARGET] [CARGO OPTIONS...]
#
# TARGET defaults to x86_64-pc-windows-msvc on Windows and
# x86_64-pc-windows-gnu on other systems. The Rust standard library for the
# target must be installed (with a rustup toolchain: rustup target add TARGET).
# The GNU target also needs the MinGW-w64 C compiler (x86_64-w64-mingw32-gcc)
# because ring and rquickjs compile C code.
set -euo pipefail
cd "$(dirname "$0")/../.."

CARGO="${CARGO:-cargo}"
RUSTC="${RUSTC:-rustc}"
host_windows=0
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) host_windows=1; default_target="x86_64-pc-windows-msvc" ;;
  *) default_target="x86_64-pc-windows-gnu" ;;
esac
TARGET="${1:-$default_target}"
if [ "$#" -gt 0 ]; then shift; fi

if ! command -v "$CARGO" >/dev/null 2>&1; then
  echo "check-target: cargo not found (set CARGO)" >&2
  exit 2
fi
if ! command -v "$RUSTC" >/dev/null 2>&1; then
  echo "check-target: rustc not found (set RUSTC)" >&2
  exit 2
fi

libdir="$("$RUSTC" --print target-libdir --target "$TARGET" 2>/dev/null || true)"
if [ -z "$libdir" ] || [ ! -d "$libdir" ] || ! compgen -G "$libdir/libstd-*.rlib" >/dev/null; then
  echo "check-target: the Rust standard library for $TARGET is not installed." >&2
  echo "Install it with: rustup target add $TARGET" >&2
  exit 2
fi

case "$TARGET" in
  *-windows-gnu)
    ccompiler="${CC_x86_64_pc_windows_gnu:-x86_64-w64-mingw32-gcc}"
    if ! command -v "$ccompiler" >/dev/null 2>&1; then
      echo "check-target: $ccompiler not found; the GNU Windows target needs the MinGW-w64 C compiler for ring and rquickjs." >&2
      exit 2
    fi
    ;;
  *-windows-msvc)
    if [ "$host_windows" = "0" ]; then
      ccompiler="${CC_x86_64_pc_windows_msvc:-}"
      if [ -z "$ccompiler" ] && command -v cl.exe >/dev/null 2>&1; then
        ccompiler="cl.exe"
      fi
      if [ -z "$ccompiler" ] || ! command -v "$ccompiler" >/dev/null 2>&1; then
        echo "check-target: no MSVC C compiler configured (set CC_x86_64_pc_windows_msvc); the MSVC Windows target on a non-Windows host needs it for ring and rquickjs." >&2
        exit 2
      fi
    fi
    ;;
esac

echo "== cargo check --workspace --all-targets --target $TARGET =="
"$CARGO" check --workspace --all-targets --target "$TARGET" "$@"
