#!/bin/sh
# Double-click launcher for macOS: starts Formularly and keeps the Terminal window
# open when startup fails so the message can be read.
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
"$HERE/formularly.sh" "$@"
status=$?
if [ "$status" -ne 0 ]; then
  printf '\nFormularly exited with code %s.\nPress Return to close this window.' "$status"
  read -r _ || true
fi
exit "$status"
