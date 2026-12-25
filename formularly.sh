#!/bin/sh
# Formularly launcher for Linux and macOS: runs the native application binary,
# building it with Cargo on first use when only the source tree is present.
set -u
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BIN=""
for candidate in "$FORMULARLY_BIN" "$HERE/bin/formularly" "$HERE/target/release/formularly" "$HERE/native/target/release/formularly" "$HERE/target/debug/formularly"; do
  if [ -n "${candidate:-}" ] && [ -x "$candidate" ]; then BIN="$candidate"; break; fi
done
if [ -z "$BIN" ]; then
  if command -v formularly >/dev/null 2>&1; then
    BIN=$(command -v formularly)
  elif command -v cargo >/dev/null 2>&1 && [ -f "$HERE/Cargo.toml" ]; then
    (cd "$HERE" && cargo build --release -p formularly-cli >&2) || {
      printf 'Formularly could not be built. Install Rust from https://rustup.rs and run this file again.\n' >&2
      exit 1
    }
    BIN="$HERE/target/release/formularly"
  fi
fi
if [ -z "$BIN" ] || [ ! -x "$BIN" ]; then
  printf 'Formularly binary not found. Build it with: cargo build --release -p formularly-cli\n' >&2
  exit 1
fi
FORMULARLY_ROOT="$HERE" exec "$BIN" "$@"
