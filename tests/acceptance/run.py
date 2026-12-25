#!/usr/bin/env python3
"""Single entry point for the calculator acceptance suite.

Runs the JavaScript and Python harness self-tests, validates the fixtures, and
runs either or both language adapters against the same suite. The merged report
is printed as text and can be written as JSON with --json.

Examples:
  python3 run.py                                   # self-tests + fixture validation
  python3 run.py --self-tests --json report.json
  python3 run.py --suite examples/smoke \
      --js-adapter examples/smoke-adapter.mjs \
      --py-adapter examples/smoke_adapter.py:adapter --json smoke-report.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PACK = Path(__file__).resolve().parent
VERSION = "1.0.0"


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Run Formularly calculator acceptance checks in both languages.")
    parser.add_argument("--suite", help="Fixture directory (default: fixtures)")
    parser.add_argument("--js-adapter", help="JavaScript adapter module file")
    parser.add_argument("--js-adapter-config", help="JSON config passed to the JS adapter factory")
    parser.add_argument("--py-adapter", help="Python adapter as module:attribute or file.py[:attribute]")
    parser.add_argument("--py-adapter-config", help="JSON config passed to the Python adapter factory")
    parser.add_argument("--node", help="Path to the node executable (default: node on PATH or NODE env)")
    parser.add_argument("--self-tests", action="store_true", help="Run node --test and python unittest suites")
    parser.add_argument("--no-self-tests", action="store_true", help="Skip harness self-tests")
    parser.add_argument("--validate", action="store_true", help="Validate fixtures with both loaders and exit")
    parser.add_argument("--strict", action="store_true", help="Fail when anything is skipped")
    parser.add_argument("--strict-ops", action="store_true", help="Fail when an adapter reports unsupported_operation")
    parser.add_argument("--budget-scale", type=float, default=1.0, help="Multiply benchmark budgets (default 1)")
    parser.add_argument("--groups", help="Comma-separated fixture groups")
    parser.add_argument("--ids", help="Comma-separated id prefixes")
    parser.add_argument("--no-benchmarks", action="store_true", help="Skip benchmarks")
    parser.add_argument("--no-properties", action="store_true", help="Skip properties")
    parser.add_argument("--json", help="Write the merged JSON report to a file, or - for stdout only")
    parser.add_argument("--quiet", action="store_true", help="Suppress the text summary")
    parser.add_argument("--verbose", action="store_true", help="Include test output tails in the report")
    return parser.parse_args(argv)


def find_node(explicit=None):
    candidates = [explicit, os.environ.get("NODE"), shutil.which("node"), shutil.which("nodejs")]
    for candidate in candidates:
        if candidate and Path(candidate).exists() or (candidate and shutil.which(candidate)):
            return candidate
    return None


def run_command(cmd, cwd=None):
    started = time.perf_counter()
    completed = subprocess.run(
        cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=1800,
    )
    return {
        "exitCode": completed.returncode,
        "durationMs": round((time.perf_counter() - started) * 1000, 3),
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def common_flags(args):
    flags = []
    if args.strict:
        flags.append("--strict")
    if args.strict_ops:
        flags.append("--strict-ops")
    if args.budget_scale != 1.0:
        flags.extend(["--budget-scale", str(args.budget_scale)])
    if args.groups:
        flags.extend(["--groups", args.groups])
    if args.ids:
        flags.extend(["--ids", args.ids])
    if args.no_benchmarks:
        flags.append("--no-benchmarks")
    if args.no_properties:
        flags.append("--no-properties")
    return flags


def run_js_self_tests(node):
    if not node:
        return {"ok": False, "available": False, "error": "node executable not found; pass --node or put node on PATH"}
    test_files = sorted(str(p) for p in (PACK / "js" / "test").glob("*.test.mjs"))
    result = run_command([node, "--test", "--test-reporter=tap", *test_files], cwd=PACK)
    output = result["stdout"] + "\n" + result["stderr"]
    tests = re.search(r"# tests (\d+)", output)
    passed = re.search(r"# pass (\d+)", output)
    failed = re.search(r"# fail (\d+)", output)
    entry = {
        "ok": result["exitCode"] == 0,
        "available": True,
        "exitCode": result["exitCode"],
        "durationMs": result["durationMs"],
        "tests": int(tests.group(1)) if tests else None,
        "passed": int(passed.group(1)) if passed else None,
        "failed": int(failed.group(1)) if failed else None,
        "command": [node, "--test", "--test-reporter=tap", "js/test/*.test.mjs"],
    }
    if result["exitCode"] != 0:
        entry["outputTail"] = output[-4000:]
    return entry


def run_py_self_tests():
    result = run_command([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"], cwd=PACK / "py")
    output = result["stdout"] + "\n" + result["stderr"]
    ran = re.search(r"Ran (\d+) tests?", output)
    failed_match = re.search(r"FAILED \(([^)]*)\)", output)
    failures = errors = 0
    if failed_match:
        f = re.search(r"failures=(\d+)", failed_match.group(1))
        e = re.search(r"errors=(\d+)", failed_match.group(1))
        failures = int(f.group(1)) if f else 0
        errors = int(e.group(1)) if e else 0
    ran_count = int(ran.group(1)) if ran else None
    entry = {
        "ok": result["exitCode"] == 0,
        "available": True,
        "exitCode": result["exitCode"],
        "durationMs": result["durationMs"],
        "tests": ran_count,
        "passed": (ran_count - failures - errors) if ran_count is not None else None,
        "failed": failures + errors if failed_match else 0,
        "command": [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
    }
    if result["exitCode"] != 0:
        entry["outputTail"] = output[-4000:]
    return entry


def run_adapter(language, cmd, cwd):
    result = run_command(cmd, cwd=cwd)
    entry = {"ok": False, "exitCode": result["exitCode"], "durationMs": result["durationMs"]}
    if result["stdout"].strip():
        try:
            report = json.loads(result["stdout"])
            entry["ok"] = result["exitCode"] == 0 and report.get("summary", {}).get("ok", False)
            entry["report"] = report
            return entry
        except json.JSONDecodeError as exc:
            entry["error"] = f"runner did not return JSON: {exc}"
            entry["stdoutTail"] = result["stdout"][-2000:]
    else:
        entry["error"] = "runner produced no output"
    if result["stderr"].strip():
        entry["stderrTail"] = result["stderr"][-2000:]
    return entry


def validate_suite(args, node):
    suite_dir = str(Path(args.suite).resolve()) if args.suite else str(PACK / "fixtures")
    validators = {"javascript": None, "python": None}
    if node:
        res = run_command([node, str(PACK / "bin" / "run-acceptance.mjs"), "--suite", suite_dir, "--validate"], cwd=PACK)
        try:
            validators["javascript"] = json.loads(res["stdout"])
        except json.JSONDecodeError:
            validators["javascript"] = {"ok": False, "error": res["stderr"] or res["stdout"]}
    else:
        validators["javascript"] = {"ok": False, "error": "node executable not found"}
    res = run_command([sys.executable, str(PACK / "bin" / "run-acceptance.py"), "--suite", suite_dir, "--validate"], cwd=PACK)
    try:
        validators["python"] = json.loads(res["stdout"])
    except json.JSONDecodeError:
        validators["python"] = {"ok": False, "error": res["stderr"] or res["stdout"]}
    return validators


def zero_summary():
    return {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}


def add_summaries(reports):
    combined = {"cases": zero_summary(), "properties": zero_summary(), "benchmarks": zero_summary(), "totals": zero_summary()}
    for report in reports:
        summary = report.get("summary", {})
        for key in ("cases", "properties", "benchmarks", "totals"):
            source = summary.get(key, {})
            for field in ("total", "passed", "failed", "skipped", "errors"):
                combined[key][field] += int(source.get(field, 0) or 0)
    combined["ok"] = (
        combined["totals"]["failed"] == 0 and combined["totals"]["errors"] == 0
        and all(report.get("summary", {}).get("ok", False) for report in reports)
    )
    return combined


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    started_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    started = time.perf_counter()
    node = find_node(args.node)
    suite_dir = str(Path(args.suite).resolve()) if args.suite else str(PACK / "fixtures")
    report = {
        "tool": "formularly-calculator-acceptance-runner",
        "version": VERSION,
        "startedAt": started_at,
        "suiteDir": suite_dir,
        "node": node,
        "selfTests": {},
        "adapters": {},
        "validators": {},
    }

    if args.validate:
        report["validators"] = validate_suite(args, node)
        report["ok"] = all(v and v.get("ok") for v in report["validators"].values())
        report["durationMs"] = round((time.perf_counter() - started) * 1000, 3)
        text = json.dumps(report, indent=2)
        if args.json and args.json != "-":
            Path(args.json).write_text(text + "\n", encoding="utf-8")
        if args.json != "-":
            print(text)
        else:
            print(text)
        return 0 if report["ok"] else 1

    run_self = args.self_tests or (not args.js_adapter and not args.py_adapter and not args.no_self_tests)
    if args.no_self_tests:
        run_self = False
    if not run_self and not args.js_adapter and not args.py_adapter:
        print("Nothing to run: pass --self-tests, --validate, --js-adapter or --py-adapter", file=sys.stderr)
        return 2

    if run_self:
        report["selfTests"]["javascript"] = run_js_self_tests(node)
        report["selfTests"]["python"] = run_py_self_tests()
    if not args.js_adapter and not args.py_adapter:
        report["validators"] = validate_suite(args, node)

    if args.js_adapter:
        if not node:
            report["adapters"]["javascript"] = {"ok": False, "error": "node executable not found; pass --node or put node on PATH"}
        else:
            cmd = [
                node, str(PACK / "bin" / "run-acceptance.mjs"), "--suite", suite_dir,
                "--adapter", args.js_adapter, "--json", "-", "--quiet", *common_flags(args),
            ]
            if args.js_adapter_config:
                cmd.extend(["--adapter-config", args.js_adapter_config])
            report["adapters"]["javascript"] = run_adapter("javascript", cmd, PACK)

    if args.py_adapter:
        cmd = [
            sys.executable, str(PACK / "bin" / "run-acceptance.py"), "--suite", suite_dir,
            "--adapter", args.py_adapter, "--json", "-", "--quiet", *common_flags(args),
        ]
        if args.py_adapter_config:
            cmd.extend(["--adapter-config", args.py_adapter_config])
        report["adapters"]["python"] = run_adapter("python", cmd, PACK)

    adapter_reports = [entry["report"] for entry in report["adapters"].values() if entry and entry.get("report")]
    report["summary"] = add_summaries(adapter_reports)
    self_ok = all(entry.get("ok") for entry in report["selfTests"].values()) if report["selfTests"] else True
    adapters_ok = all(entry.get("ok") for entry in report["adapters"].values()) if report["adapters"] else True
    validators_ok = all(entry.get("ok") for entry in report["validators"].values()) if report["validators"] else True
    report["ok"] = self_ok and adapters_ok and validators_ok
    report["durationMs"] = round((time.perf_counter() - started) * 1000, 3)

    if args.json == "-":
        print(json.dumps(report, indent=2))
    else:
        if args.json:
            Path(args.json).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if not args.quiet:
            lines = [f"Formularly calculator acceptance runner {VERSION}"]
            for language, entry in report["selfTests"].items():
                if entry.get("ok"):
                    lines.append(f"  {language} self-tests: PASS ({entry.get('passed')}/{entry.get('tests')})")
                else:
                    lines.append(f"  {language} self-tests: FAIL ({entry.get('error', 'see report')})")
            for language, entry in report["validators"].items():
                if entry and entry.get("ok"):
                    counts = entry.get("counts", {})
                    lines.append(f"  {language} fixture validation: PASS ({counts.get('cases', 0)} cases, {counts.get('properties', 0)} properties, {counts.get('benchmarks', 0)} benchmarks)")
                else:
                    lines.append(f"  {language} fixture validation: FAIL — {entry.get('error', 'see report') if entry else 'not run'}")
            for language, entry in report["adapters"].items():
                if entry.get("report"):
                    summary = entry["report"]["summary"]
                    totals = summary["totals"]
                    lines.append(
                        f"  {language} adapter: {'PASS' if entry.get('ok') else 'FAIL'} — "
                        f"cases {summary['cases']['passed']}/{summary['cases']['total']}, "
                        f"properties {summary['properties']['passed']}/{summary['properties']['total']}, "
                        f"benchmarks {summary['benchmarks']['passed']}/{summary['benchmarks']['total']}, "
                        f"skipped {totals['skipped']}"
                    )
                else:
                    lines.append(f"  {language} adapter: ERROR — {entry.get('error', 'no report')}")
            lines.append("RESULT: PASS" if report["ok"] else "RESULT: FAIL")
            print("\n".join(lines))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
