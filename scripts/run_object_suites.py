#!/usr/bin/env python3
"""Run each per-package suite under tests/suites in its own pytest process.

The suites ship their own ``support``/``_support`` helpers with the same module
names, so they must be collected separately rather than in one pytest run.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = ROOT / "tests" / "suites"


def pytest_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("pytest") is not None


def main() -> int:
    totals = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    lines = []
    failed = False
    suites = sorted(p for p in SUITES.iterdir() if p.is_dir() and not p.name.startswith("__"))
    if not pytest_available():
        reason = (
            "pytest is not installed; install the development requirements "
            "(pip install -r requirements-dev.txt) to run the object suites"
        )
        for suite in suites:
            print(f"{suite.name}: skipped ({reason})")
        print(f"TOTAL: 0 passed, 0 failed, {len(suites)} suites skipped ({reason})")
        return 0
    for suite in suites:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", str(suite), "-q"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        tail = [line for line in output.splitlines() if line.strip()]
        summary = next((line for line in reversed(tail) if re.search(r"\d+ (passed|failed|error|skipped)", line)), tail[-1] if tail else "")
        counts = {key: int(value) for value, key in re.findall(r"(\d+) (passed|failed|skipped|error|errors)", summary)}
        passed = counts.get("passed", 0)
        failed_count = counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0)
        skipped = counts.get("skipped", 0)
        totals["passed"] += passed
        totals["failed"] += failed_count
        totals["skipped"] += skipped
        lines.append(f"{suite.name}: {passed} passed, {failed_count} failed, {skipped} skipped  [exit {proc.returncode}]")
        if proc.returncode != 0:
            failed = True
            print(f"--- {suite.name} output ---")
            print(output[-2000:])
    for line in lines:
        print(line)
    print(f"TOTAL: {totals['passed']} passed, {totals['failed']} failed, {totals['skipped']} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
