#!/usr/bin/env bash
# Headless smoke test of the Formularly LibreOffice Writer extension.
#
# Runs a real Writer document in a real headless LibreOffice: installs the
# .oxt into a throwaway profile, starts the Formularly service, copies LaTeX to
# the clipboard, runs every menu command through the script provider, and
# saves/reopens the document.
#
# Environment:
#   LIBREOFFICE_HOME      LibreOffice tree containing program/soffice (required)
#   PROJECT_ROOT          Project root (default: two directories above this script)
#   EXT_SRC               Extension source directory (default: PROJECT_ROOT/integrations/libreoffice)
#   PYTHON                Python used for the service and for building the .oxt
#                         (default: python3)
#   FORMULARLY_SERVE_CMD  Optional command line for the service; default is
#                         "$PYTHON -m equation_editor serve ..." run from the
#                         project root.
#   PORT                  UNO socket port (default 2012)
#   API_PORT              service port (default PORT + 5)
#   KEEP_WORKDIR=1        keep the temporary profile/documents after the run
set -u
ROOT=$(cd "${PROJECT_ROOT:-$(dirname "$0")/../..}" && pwd)
SMOKE_DIR=$(cd "$(dirname "$0")" && pwd)
PYTHON="${PYTHON:-python3}"
EXT_SRC="${EXT_SRC:-$ROOT/integrations/libreoffice}"
PORT="${PORT:-2012}"
API_PORT="${API_PORT:-$((PORT + 5))}"
LO_HOME="${LIBREOFFICE_HOME:-}"
if [ -z "$LO_HOME" ] || [ ! -x "$LO_HOME/program/soffice" ]; then
  echo "Set LIBREOFFICE_HOME to a LibreOffice tree containing program/soffice." >&2
  exit 2
fi
WORKDIR="${SMOKE_WORKDIR:-$(mktemp -d "${TMPDIR:-/tmp}/formularly-lo-smoke.XXXXXX")}"
mkdir -p "$WORKDIR/profile/user/Scripts/python" "$WORKDIR/home" "$WORKDIR/tmp"
PROFILE="$WORKDIR/profile"
OXT="$WORKDIR/formularly-libreoffice.oxt"

cleanup() {
  if [ -n "${SPID:-}" ]; then
    command -v pkill >/dev/null 2>&1 && pkill -P "$SPID" 2>/dev/null
    kill "$SPID" 2>/dev/null
  fi
  [ -n "${APID:-}" ] && kill "$APID" 2>/dev/null
  if [ "${KEEP_WORKDIR:-0}" = "1" ]; then
    echo "workdir: $WORKDIR"
  else
    rm -rf "$WORKDIR"
  fi
}
trap cleanup EXIT

# Build the .oxt exactly like scripts/build_dist.py (files only, sorted).
"$PYTHON" - "$EXT_SRC" "$OXT" <<'PY'
import sys
import zipfile
from pathlib import Path
root, out = Path(sys.argv[1]), Path(sys.argv[2])
files = sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for p in files:
        z.write(p, p.relative_to(root).as_posix())
PY

HOME="$WORKDIR/home" "$LO_HOME/program/unopkg" add \
  -env:UserInstallation="file://$PROFILE" "$OXT" > "$WORKDIR/unopkg.log" 2>&1 || {
    echo "unopkg add failed:" >&2
    tail -10 "$WORKDIR/unopkg.log" >&2
    exit 2
  }
cp "$SMOKE_DIR/libreoffice_smoke_driver.py" \
  "$PROFILE/user/Scripts/python/libreoffice_smoke_driver.py"

export EQUATION_SERVICE_URL="http://127.0.0.1:${API_PORT}"
export BROWSER="$WORKDIR/fakebrowser.sh"
export LO_BROWSER_LOG="$WORKDIR/browser.log"
export LO_SMOKE_PKG="formularly-libreoffice.oxt"
export LO_SMOKE_OUT="$WORKDIR/results.json"
export LO_SMOKE_DOC="$WORKDIR/equation-smoke.odt"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "$LO_BROWSER_LOG"\n' > "$BROWSER"
chmod +x "$BROWSER"

if [ -n "${FORMULARLY_SERVE_CMD:-}" ]; then
  ( cd "$ROOT" && exec sh -c "$FORMULARLY_SERVE_CMD" ) > "$WORKDIR/api.log" 2>&1 &
else
  ( cd "$ROOT" && exec "$PYTHON" -m equation_editor serve --host 127.0.0.1 --port "$API_PORT" \
      --no-browser --quiet ) > "$WORKDIR/api.log" 2>&1 &
fi
APID=$!
READY=0
for _ in $(seq 1 160); do
  if curl -sS -m 1 -H "X-Formularly-Client: local" "http://127.0.0.1:${API_PORT}/api/health" >/dev/null 2>&1; then READY=1; break; fi
  sleep 0.25
done
if [ "$READY" != 1 ]; then
  echo "Formularly service did not start:" >&2
  head -20 "$WORKDIR/api.log" >&2
  exit 1
fi

( HOME="$WORKDIR/home" TMPDIR="$WORKDIR/tmp" exec "$LO_HOME/program/soffice" \
  -env:UserInstallation="file://$PROFILE" \
  --headless --invisible --norestore --nologo --nodefault --nofirststartwizard \
  --accept="socket,host=127.0.0.1,port=${PORT};urp;StarOffice.ComponentContext" ) \
  > "$WORKDIR/soffice.log" 2>&1 &
SPID=$!
sleep 4
"$LO_HOME/program/python" "$SMOKE_DIR/invoke_libreoffice_smoke.py" "$PORT" 2>&1 | head -40

"$PYTHON" - "$LO_SMOKE_OUT" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as exc:
    print("no results file:", exc)
    raise SystemExit(1)
passed = sum(1 for r in data["results"] if r["ok"])
print("SUMMARY %d/%d %s" % (passed, len(data["results"]), "OK" if data["ok"] else "FAILED"))
for r in data["results"]:
    if not r["ok"]:
        print("FAIL", r["name"], "::", r["detail"][:300])
raise SystemExit(0 if data["ok"] else 1)
PY
RC=$?
exit $RC
