"""Command-line interface for eqguard.

Commands::

    python -m eqguard scan PACKAGE [--json REPORT] [--quarantine DIR]
    python -m eqguard payload FILE [--json] [--digest HEX]
    python -m eqguard extract PACKAGE PART DEST [--overwrite]
    python -m eqguard check-svg FILE
    python -m eqguard inspect-png FILE

Exit status is 0 when the checked object is acceptable, 2 when a finding or
verdict blocks it, and 1 for unreadable input or usage errors.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .canonical import classify_bytes
from .errors import EqGuardError
from .limits import ArchiveLimits, IntakeLimits
from .pngsafe import inspect_png
from .quarantine import QuarantineSink
from .scan import scan_file
from .svgsafe import check_svg
from .ziputil import open_package, safe_extract


def _write_json(path: Optional[str], text: str) -> None:
    if path is None:
        return
    out = Path(path)
    out.write_text(text + "\n", encoding="utf-8")


def _cmd_scan(args: argparse.Namespace) -> int:
    src = Path(args.package)
    if not src.is_file():
        print(f"error: no such file: {src}", file=sys.stderr)
        return 1
    limits = IntakeLimits()
    if any(v is not None for v in (args.max_entries, args.max_entry_bytes,
                                   args.max_total_bytes, args.max_archive_bytes)):
        changes = {}
        if args.max_entries is not None:
            changes["max_entries"] = args.max_entries
        if args.max_entry_bytes is not None:
            changes["max_entry_bytes"] = args.max_entry_bytes
        if args.max_total_bytes is not None:
            changes["max_total_bytes"] = args.max_total_bytes
        if args.max_archive_bytes is not None:
            changes["max_archive_bytes"] = args.max_archive_bytes
        limits = limits.with_archive(**changes)
    sink = QuarantineSink(args.quarantine) if args.quarantine else None
    report = scan_file(src, limits, sink=sink)
    print(report.summary())
    for finding in report.findings:
        where = f" [{finding.part}]" if finding.part else ""
        print(f"  {finding.severity}: {finding.code}{where} {finding.message}".rstrip())
    for cand in report.candidates:
        ident = f" id={cand.id}" if cand.id else ""
        print(f"  equation: {cand.status} {cand.media_kind}{ident} {cand.locator}")
    if args.json:
        _write_json(args.json, report.to_json())
    return 0 if report.ok else 2


def _cmd_payload(args: argparse.Namespace) -> int:
    if args.file == "-":
        data = sys.stdin.buffer.read()
    else:
        src = Path(args.file)
        if not src.is_file():
            print(f"error: no such file: {src}", file=sys.stderr)
            return 1
        data = src.read_bytes()
    verdict = classify_bytes(data, expected_digest=args.digest)
    payload = verdict.to_dict()
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(f"{verdict.status} (integrity: {verdict.integrity})")
        if verdict.id:
            print(f"  id: {verdict.id}")
        if verdict.rev is not None:
            print(f"  rev: {verdict.rev}")
        for reason in verdict.reasons:
            print(f"  reason: {reason}")
        for detail in verdict.details:
            print(f"  detail: {detail}")
    return 0 if verdict.status == "own" else 2


def _cmd_extract(args: argparse.Namespace) -> int:
    src = Path(args.package)
    if not src.is_file():
        print(f"error: no such file: {src}", file=sys.stderr)
        return 1
    try:
        pkg = open_package(src)
        dest = safe_extract(pkg, args.part, args.dest, overwrite=args.overwrite)
    except EqGuardError as exc:
        print(f"error: {exc.code}: {exc}", file=sys.stderr)
        return 2
    print(dest)
    return 0


def _cmd_check_svg(args: argparse.Namespace) -> int:
    src = Path(args.file)
    if not src.is_file():
        print(f"error: no such file: {src}", file=sys.stderr)
        return 1
    verdict = check_svg(src.read_bytes())
    print("ok" if verdict.ok else "unsafe")
    for reason in verdict.reasons:
        print(f"  reason: {reason}")
    return 0 if verdict.ok else 2


def _cmd_inspect_png(args: argparse.Namespace) -> int:
    src = Path(args.file)
    if not src.is_file():
        print(f"error: no such file: {src}", file=sys.stderr)
        return 1
    try:
        info = inspect_png(src.read_bytes())
    except EqGuardError as exc:
        print(f"error: {exc.code}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(info.to_dict(), ensure_ascii=False, sort_keys=True, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eqguard", description="Defensive intake for Formularly equation objects")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="scan a .docx/.pptx package")
    p_scan.add_argument("package")
    p_scan.add_argument("--json", metavar="REPORT")
    p_scan.add_argument("--quarantine", metavar="DIR")
    p_scan.add_argument("--max-entries", type=int)
    p_scan.add_argument("--max-entry-bytes", type=int)
    p_scan.add_argument("--max-total-bytes", type=int)
    p_scan.add_argument("--max-archive-bytes", type=int)
    p_scan.set_defaults(func=_cmd_scan)

    p_payload = sub.add_parser("payload", help="classify a JSON payload file")
    p_payload.add_argument("file", help="payload file, or - for standard input")
    p_payload.add_argument("--json", action="store_true")
    p_payload.add_argument("--digest", metavar="HEX", help="expected SHA-256 digest")
    p_payload.set_defaults(func=_cmd_payload)

    p_extract = sub.add_parser("extract", help="safely extract one part")
    p_extract.add_argument("package")
    p_extract.add_argument("part")
    p_extract.add_argument("dest")
    p_extract.add_argument("--overwrite", action="store_true")
    p_extract.set_defaults(func=_cmd_extract)

    p_svg = sub.add_parser("check-svg", help="check an SVG picture")
    p_svg.add_argument("file")
    p_svg.set_defaults(func=_cmd_check_svg)

    p_png = sub.add_parser("inspect-png", help="show PNG facts and text chunks")
    p_png.add_argument("file")
    p_png.set_defaults(func=_cmd_inspect_png)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
