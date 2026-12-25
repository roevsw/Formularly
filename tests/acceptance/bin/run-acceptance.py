#!/usr/bin/env python3
"""Command line runner for the calculator acceptance suite (Python adapters)."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import sys
from pathlib import Path

PACK_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(PACK_ROOT / "py"))

from formularly_acceptance import (  # noqa: E402
    load_suite, run_suite, format_summary, pick_adapter, DEFAULT_SUITE_DIR,
)


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Run the Formularly calculator acceptance suite.")
    parser.add_argument("--adapter", help="Adapter as module:attribute, file.py or file.py:attribute")
    parser.add_argument("--adapter-config", help="JSON file passed to createAdapter(config)")
    parser.add_argument("--suite", help="Fixture directory (default: fixtures)")
    parser.add_argument("--groups", help="Comma-separated fixture groups to run")
    parser.add_argument("--ids", help="Comma-separated id prefixes to run")
    parser.add_argument("--strict", action="store_true", help="Fail when anything is skipped")
    parser.add_argument("--strict-ops", action="store_true", help="Fail when unsupported_operation is reported")
    parser.add_argument("--budget-scale", type=float, default=1.0, help="Multiply benchmark budgets (default 1)")
    parser.add_argument("--no-benchmarks", action="store_true", help="Skip benchmarks")
    parser.add_argument("--no-properties", action="store_true", help="Skip properties")
    parser.add_argument("--validate", action="store_true", help="Validate fixtures only")
    parser.add_argument("--list", action="store_true", help="List fixture, property and benchmark ids")
    parser.add_argument("--json", help="Write the JSON report to a file, or to stdout with -")
    parser.add_argument("--quiet", action="store_true", help="Suppress the human-readable summary")
    return parser.parse_args(argv)


def validation_report(suite):
    groups = {}
    for case in suite["cases"]:
        groups[case["group"]] = groups.get(case["group"], 0) + 1
    return {
        "ok": len(suite["validation_errors"]) == 0,
        "suite": suite["manifest"]["name"],
        "version": suite["manifest"]["version"],
        "dir": suite["dir"],
        "errors": suite["validation_errors"],
        "counts": {
            "cases": len(suite["cases"]),
            "properties": len(suite["properties"]),
            "benchmarks": len(suite["benchmarks"]),
            "groups": groups,
            "acceptanceChecks": len(suite["manifest"].get("acceptanceChecks", [])),
        },
    }


def load_adapter(spec, config_path):
    config = None
    if config_path:
        config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if spec.endswith(".py") or ".py:" in spec:
        file_part, _, attr = spec.partition(":")
        path = Path(file_part).resolve()
        module_spec = importlib.util.spec_from_file_location("formularly_acceptance_adapter", path)
        if module_spec is None or module_spec.loader is None:
            raise RuntimeError(f"Cannot load adapter file {path}")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        if attr:
            candidate = getattr(module, attr)
        else:
            candidate = getattr(module, "adapter", None)
            if candidate is None:
                candidate = getattr(module, "invoke", None)
            if candidate is None:
                candidate = module
    else:
        module_name, sep, attr = spec.partition(":")
        module = importlib.import_module(module_name)
        if sep:
            candidate = getattr(module, attr)
        else:
            candidate = getattr(module, "adapter", None)
            if candidate is None:
                candidate = getattr(module, "invoke", None)
            if candidate is None:
                candidate = module
    adapter = pick_adapter(candidate, config)
    if adapter is None:
        raise RuntimeError(f"Adapter spec {spec!r} does not resolve to a callable or an object with invoke(request)")
    return adapter


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.budget_scale <= 0:
        print("--budget-scale must be positive", file=sys.stderr)
        return 2
    suite_dir = Path(args.suite).resolve() if args.suite else DEFAULT_SUITE_DIR
    try:
        suite = load_suite(suite_dir)
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        return 2
    if args.validate:
        report = validation_report(suite)
        text = json.dumps(report, indent=2)
        if args.json and args.json != "-":
            Path(args.json).write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        return 0 if report["ok"] else 1
    if args.list:
        data = {
            "cases": [{"id": c["id"], "group": c["group"], "op": c["op"]} for c in suite["cases"]],
            "properties": [{"id": p["id"], "kind": p["kind"]} for p in suite["properties"]],
            "benchmarks": [{"id": b["id"], "op": b["op"], "budgetMs": b["budgetMs"]} for b in suite["benchmarks"]],
        }
        print(json.dumps(data, indent=2))
        return 0
    if not args.adapter:
        print("--adapter is required unless --validate, --list or --help is used", file=sys.stderr)
        return 2
    if suite["validation_errors"]:
        print("Suite validation failed:\n" + "\n".join(suite["validation_errors"][:20]), file=sys.stderr)
        return 2
    try:
        adapter = load_adapter(args.adapter, args.adapter_config)
    except Exception as exc:  # noqa: BLE001
        print(f"Cannot load adapter: {exc}", file=sys.stderr)
        return 2
    report = run_suite(adapter, suite, {
        "language": "python",
        "adapterName": args.adapter,
        "groups": [s.strip() for s in args.groups.split(",") if s.strip()] if args.groups else [],
        "ids": [s.strip() for s in args.ids.split(",") if s.strip()] if args.ids else [],
        "strict": args.strict,
        "strictOps": args.strict_ops,
        "budgetScale": args.budget_scale,
        "runBenchmarks": not args.no_benchmarks,
        "runProperties": not args.no_properties,
    })
    if args.json == "-":
        print(json.dumps(report, indent=2))
    else:
        if args.json:
            Path(args.json).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if not args.quiet:
            print(format_summary(report))
    return 0 if report["summary"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
