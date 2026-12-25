#!/usr/bin/env python3
"""Run the JavaScript and Python test suites from one command.

Usage:  python3 scripts/run_chem_tests.py

Node.js 20 or newer is needed for the JavaScript suite; the Python suite uses
only the standard library. Works on Windows, macOS and Linux because it only
uses ``sys.executable`` and ``shutil.which``.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    status = 0
    node = shutil.which("node")
    if node is None:
        print("node was not found on PATH; the JavaScript suite was not run.")
        status = 1
    else:
        files = sorted(str(p) for p in (ROOT / "tests" / "js").rglob("*.test.*"))
        if not files:
            print("no JavaScript test files found under tests/js")
            status = 1
        else:
            print("== node --test ==", flush=True)
            proc = subprocess.run([node, "--test", *files], cwd=str(ROOT))
            if proc.returncode != 0:
                status = 1
    print("== python3 -m unittest ==", flush=True)
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
        cwd=str(ROOT),
    )
    if proc.returncode != 0:
        status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
