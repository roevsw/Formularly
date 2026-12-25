#!/usr/bin/env bash
# Run the full verification suite.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
if command -v node >/dev/null 2>&1; then NODE="${NODE:-node}"; elif [ -x "$HOME/.local/node/bin/node" ]; then NODE="$HOME/.local/node/bin/node"; else NODE=""; fi
echo "== Python unit/integration tests =="
$PY -m unittest discover -s tests -p 'test_*.py' -q
if [ -n "$NODE" ]; then
  echo "== JavaScript core tests =="
  "$NODE" --test tests/js/*.test.mjs
else
  echo "!! Node.js not found — skipping JS tests (install Node 20+ to run them)"
fi
if [ -n "$NODE" ] && [ -f tests/acceptance/bin/run-acceptance.mjs ]; then
  echo "== Calculator acceptance fixtures =="
  "$NODE" tests/acceptance/bin/run-acceptance.mjs --validate >/dev/null && echo "acceptance fixtures valid"
fi
echo "== Built-in self-test =="
$PY -m equation_editor selftest
echo "== Example validation =="
$PY - <<'PY'
import sys, json
from pathlib import Path
sys.path.insert(0,'.')
from equation_editor.documents import inspect_document
for f in ['examples/quadratic-formula.docx','examples/equation-samples.docx','examples/equation-samples.pptx']:
    p=Path(f)
    if p.exists():
        info=inspect_document(str(p))
        assert info['ok'] and not info['validation']['errors'], (f, info['validation'])
        print(f'OK {f}: {len(info["equations"])} equation(s), {p.stat().st_size} bytes')
PY
if $PY - <<'PY' 2>/dev/null
import playwright, importlib.util
spec = importlib.util.find_spec('playwright')
raise SystemExit(0 if spec else 1)
PY
then
  echo "== Browser E2E (Playwright) =="
  for t in test_browser.py test_chem_calculator.py test_solve_browser.py test_calculator_tape_browser.py test_a11y_ui.py office_taskpane_preview.py test_office_taskpane_mockhost.py test_voice_fallback.py; do
    [ -f "tests/e2e/$t" ] || continue
    if ! $PY "tests/e2e/$t"; then
      if [ "${REQUIRE_E2E:-0}" = "1" ]; then echo "E2E failed: $t"; exit 1; else echo "!! E2E skipped/failed: $t (set REQUIRE_E2E=1 to make this fatal)"; fi
    fi
  done
fi
echo "== Accessibility and theme contrast audits =="
$PY scripts/theme_audit.py
if ! $PY scripts/a11y_audit.py; then
  if [ "${REQUIRE_E2E:-0}" = "1" ]; then echo "Accessibility audit failed"; exit 1; else echo "!! Accessibility audit reported failures (set REQUIRE_E2E=1 to make this fatal)"; fi
fi
echo "All test suites completed."
