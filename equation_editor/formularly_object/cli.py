"""Command line entry point: ``python -m formularly_object``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import constants as C
from .canonical import canonical_json
from .containers import PayloadError, parse_payload_bytes
from .package import scan_package


def _write_stdout(text: str) -> None:
    """Write UTF-8 text regardless of the console code page."""
    data = text + "\n"
    stream = getattr(sys.stdout, "buffer", None)
    if stream is not None:
        stream.write(data.encode("utf-8"))
        stream.flush()
    else:  # pragma: no cover - unusual stdout replacements
        sys.stdout.write(data)


def _print_json(value) -> None:
    _write_stdout(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False))


def _cmd_validate(args: argparse.Namespace) -> int:
    exit_code = 0
    reports = []
    for name in args.files:
        report = scan_package(name)
        reports.append(report)
        if not report.ok or (args.warnings_as_errors and report.warnings):
            exit_code = 1
    if args.json:
        payload = reports[0].to_dict() if len(reports) == 1 else [r.to_dict() for r in reports]
        _print_json(payload)
    else:
        for report in reports:
            status = "ok" if report.ok else "FAILED"
            stats = report.stats
            _write_stdout(f"{report.name}: {status} ({report.kind}, {stats.get('equations', 0)} equations, "
                          f"{stats.get('anchors', 0)} anchors, "
                          f"{len(report.errors)} errors, {len(report.warnings)} warnings)")
            for issue in report.errors:
                _write_stdout(f"  {issue}")
            for issue in report.warnings:
                _write_stdout(f"  {issue}")
    return exit_code


def _cmd_inspect(args: argparse.Namespace) -> int:
    exit_code = 0
    for name in args.files:
        report = scan_package(name)
        if not report.ok:
            exit_code = 1
        if args.json:
            _print_json(report.to_dict())
            continue
        _write_stdout(f"{report.name}: {report.kind} {stats_line(report)}")
        for hit in report.payloads:
            _write_stdout(f"  payload {hit.carrier:9s} {hit.part}"
                          + (f" id={hit.id} rev={hit.rev} kind={hit.kind}" if hit.id else ""))
        for anchor in report.anchors:
            pos = "" if anchor.position_half_points is None else f" position={anchor.position_half_points}"
            _write_stdout(f"  anchor  {anchor.anchor_kind:19s} {anchor.part} id={anchor.id} "
                          f"kinds={','.join(sorted(anchor.kinds))}{pos}")
        for issue in report.errors:
            _write_stdout(f"  {issue}")
    return exit_code


def stats_line(report) -> str:
    stats = report.stats
    return (f"equations={stats.get('equations', 0)} anchors={stats.get('anchors', 0)} "
            f"errors={len(report.errors)} warnings={len(report.warnings)}")


def _cmd_payload(args: argparse.Namespace) -> int:
    report = scan_package(args.file)
    hits = [h for h in report.payloads if isinstance(h.payload, dict)]
    if args.id:
        hits = [h for h in hits if h.payload.get("id") == args.id]
    if not hits:
        print("no equation payload found", file=sys.stderr)
        return 1
    payload = hits[0].payload
    text = canonical_json(payload) + "\n"
    if args.out:
        Path(args.out).write_bytes(text.encode("utf-8"))
    else:
        _print_json(payload)
    return 0


def _cmd_payload_file(args: argparse.Namespace) -> int:
    try:
        payload = parse_payload_bytes(Path(args.file).read_bytes())
    except (OSError, PayloadError) as exc:
        print(f"{args.file}: {exc}", file=sys.stderr)
        return 1
    from .model import validate_payload
    rep = validate_payload(payload, strict=not args.lenient)
    if args.json:
        _print_json({"payload": payload, **rep.to_dict()})
    else:
        _write_stdout(f"{args.file}: id={payload.get('id')} rev={payload.get('rev')} "
                      f"ok={rep.ok} errors={len(rep.errors)} warnings={len(rep.warnings)}")
        for issue in rep.errors + rep.warnings:
            _write_stdout(f"  {issue}")
    return 0 if rep.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="formularly_object",
        description="Inspect and validate Formularly equation objects in .docx and .pptx packages.")
    parser.add_argument("--version", action="version", version=f"formularly_object {C.GENERATOR}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="validate packages holding Formularly equation objects")
    p.add_argument("files", nargs="+")
    p.add_argument("--json", action="store_true")
    p.add_argument("--warnings-as-errors", action="store_true")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("inspect", help="list payloads and anchors in a package")
    p.add_argument("files", nargs="+")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_inspect)

    p = sub.add_parser("payload", help="print the canonical payload from a package")
    p.add_argument("file")
    p.add_argument("--id", default=None)
    p.add_argument("--out", default=None)
    p.set_defaults(func=_cmd_payload)

    p = sub.add_parser("check-payload", help="validate a payload JSON file on its own")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p.add_argument("--lenient", action="store_true")
    p.set_defaults(func=_cmd_payload_file)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
