#!/usr/bin/env python3
"""Run every browser end-to-end script in ``tests/e2e`` in a fixed order.

Each script starts its own server on a free port and skips cleanly when
Playwright or its Chromium build is unavailable.  By default the scripts
exercise the native ``formularly`` binary (``formularly serve``); the Python
development server is kept as an explicit fallback with ``--server python``.
Pass ``--binary PATH`` (or set ``FORMULARLY_BIN``) to choose the executable.
The runner reports one line per script and exits non-zero when any script
fails or times out.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E_DIR = ROOT / "tests" / "e2e"
TESTS_DIR = ROOT / "tests"
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from server_support import find_native_binary, selected_mode  # noqa: E402
from isolation_support import assert_isolated_env, isolated_profile  # noqa: E402


def configure_console() -> None:
    """Never let a narrow console code page turn a status line into a crash."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass

PREFERRED_ORDER = [
    "test_browser.py",
    "test_chem_calculator.py",
    "test_solve_browser.py",
    "test_calculator_tape_browser.py",
    "test_a11y_ui.py",
    "office_taskpane_preview.py",
    "test_office_taskpane_mockhost.py",
]


def discover(root: Path) -> list:
    """Return the end-to-end scripts under tests/e2e in a stable order."""
    folder = Path(root) / "tests" / "e2e"
    found = sorted(folder.glob("test_*.py"))
    extra = folder / "office_taskpane_preview.py"
    if extra.is_file():
        found.append(extra)
    order = {name: index for index, name in enumerate(PREFERRED_ORDER)}
    return sorted(found, key=lambda path: (order.get(path.name, len(order)), path.name))


def describe_server(binary: Path | None, mode: str) -> str:
    if mode == "python":
        return "Python development server (python -m equation_editor serve)"
    assert binary is not None
    try:
        version = subprocess.run(
            [str(binary), "--version"], capture_output=True, text=True, timeout=20
        ).stdout.strip()
    except Exception as exc:  # pragma: no cover - defensive
        version = f"unavailable ({exc})"
    return f"native server {binary} [{version}]"


def main(argv=None) -> int:
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(ROOT), help="repository root (default: the checkout)")
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds allowed per script")
    parser.add_argument("--server", choices=("native", "python"), default=None,
                        help="server the scripts exercise (default: native; env FORMULARLY_E2E_SERVER)")
    parser.add_argument("--binary", default=None, help="native formularly executable (sets FORMULARLY_BIN)")
    parser.add_argument("--only", action="append", default=[], metavar="SCRIPT",
                        help="run only this script file name (repeatable)")
    parser.add_argument("--list", action="store_true", help="print the scripts and exit")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    scripts = discover(root)
    if args.only:
        wanted = {Path(name).name for name in args.only}
        scripts = [path for path in scripts if path.name in wanted]
    if args.list:
        for path in scripts:
            print(path.relative_to(root).as_posix())
        return 0 if scripts else 1
    if not scripts:
        print(f"FAIL no end-to-end scripts found in {root / 'tests' / 'e2e'}")
        return 1

    mode = selected_mode(args.server)
    binary = None
    if mode == "native":
        try:
            binary = find_native_binary(root, args.binary)
        except RuntimeError as exc:
            print(f"FAIL {exc}")
            return 1

    results = []
    with isolated_profile("formularly-e2e-run-") as profile:
        env = profile.env(base=os.environ.copy())
        assert_isolated_env(env, profile.root)
        env["FORMULARLY_E2E_SERVER"] = mode
        if binary is not None:
            env["FORMULARLY_BIN"] = str(binary)
        print(f"Server: {describe_server(binary, mode)}", flush=True)
        for script in scripts:
            rel = script.relative_to(root).as_posix()
            print(f"== {rel}", flush=True)
            started = time.time()
            try:
                code = subprocess.run(
                    [sys.executable, str(script)],
                    cwd=str(root), env=env, timeout=args.timeout,
                ).returncode
            except subprocess.TimeoutExpired:
                code = -1
                print(f"FAIL {rel}: timed out after {args.timeout:.0f}s")
            elapsed = time.time() - started
            results.append((rel, code, elapsed))
            print(f"-- {rel}: exit {code} in {elapsed:.1f}s", flush=True)
    failed = [item for item in results if item[1] != 0]
    for rel, code, elapsed in results:
        print(f"{'ok  ' if code == 0 else 'FAIL'} {rel} ({elapsed:.1f}s, exit {code})")
    if failed:
        print(f"FAILED: {len(failed)} of {len(results)} browser scripts failed")
        return 1
    print(f"OK: {len(results)} browser scripts passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
