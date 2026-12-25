"""Command line interface for :mod:`zipstream`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .archive import ZipArchive
from .errors import EntryNotFoundError, ZipStreamError
from .format import METHOD_DEFLATED, METHOD_STORED
from .patcher import PackagePatcher


def _configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _entry_summary(entry) -> dict:
    return {
        "name": entry.name,
        "file_size": entry.file_size,
        "compress_size": entry.compress_size,
        "method": "deflate" if entry.compress_type == METHOD_DEFLATED else
                  "stored" if entry.compress_type == METHOD_STORED else str(entry.compress_type),
        "crc32": f"{entry.crc32:08x}",
        "date_time": list(entry.date_time),
        "zip64": entry.zip64_sizes,
        "directory": entry.is_dir,
    }


def cmd_inspect(args) -> int:
    with ZipArchive(args.file) as archive:
        entries = [_entry_summary(e) for e in archive.entries]
        data = {
            "file": str(args.file),
            "file_size": archive.file_size,
            "entries": len(archive.entries),
            "comment": archive.comment.decode("utf-8", "replace"),
            "parts": entries,
        }
    _print_json(data)
    return 0


def cmd_verify(args) -> int:
    with ZipArchive(args.file, chunk_size=args.chunk_size,
                    max_entry_size=args.max_entry_size) as archive:
        report = archive.verify(check_crc=not args.no_crc,
                                max_total_size=args.max_total_size)
    _print_json(report)
    return 0 if report["ok"] else 1


def cmd_diff(args) -> int:
    with ZipArchive(args.left) as left, ZipArchive(args.right) as right:
        left_map = {e.name: e for e in left.entries if not e.is_dir}
        right_map = {e.name: e for e in right.entries if not e.is_dir}
        added = sorted(set(right_map) - set(left_map))
        removed = sorted(set(left_map) - set(right_map))
        modified = []
        repacked = []
        identical = []
        for name in sorted(set(left_map) & set(right_map)):
            a, b = left_map[name], right_map[name]
            if a.crc32 != b.crc32 or a.file_size != b.file_size:
                modified.append(name)
            elif (a.compress_size != b.compress_size
                  or a.compress_type != b.compress_type):
                repacked.append(name)
            else:
                identical.append(name)
    data = {
        "identical": not (added or removed or modified or repacked),
        "added": added,
        "removed": removed,
        "modified": modified,
        "repacked": repacked,
        "unchanged_count": len(identical),
    }
    _print_json(data)
    return 0 if data["identical"] else 1


def cmd_extract(args) -> int:
    with ZipArchive(args.file) as archive:
        out: dict = {"file": str(args.file), "destination": str(args.dest), "written": []}
        if args.part:
            for name in args.part:
                try:
                    path = archive.extract(name, args.dest, overwrite=args.overwrite)
                except EntryNotFoundError as exc:
                    raise SystemExit(str(exc))
                out["written"].append(str(path))
        else:
            paths = archive.extract_all(args.dest, overwrite=args.overwrite,
                                        max_total_size=args.max_total_size)
            out["written"] = [str(p) for p in paths]
    _print_json(out)
    return 0


def cmd_replace(args) -> int:
    compress = METHOD_STORED if args.stored else METHOD_DEFLATED
    source = Path(args.file)
    with PackagePatcher(source, chunk_size=args.chunk_size) as pkg:
        pkg.write_file(args.part, args.input, compress_type=compress)
        diff = pkg.changes()
        target = pkg.commit(args.output, verify=not args.no_verify)
    _print_json({
        "source": str(source),
        "output": str(target),
        "part": args.part,
        "changes": diff.as_dict(),
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zipstream",
        description="Inspect, verify, diff and incrementally patch OOXML packages.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="list archive entries and metadata")
    p.add_argument("file")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("verify", help="check every entry's CRC and structure")
    p.add_argument("file")
    p.add_argument("--no-crc", action="store_true", help="skip CRC verification")
    p.add_argument("--chunk-size", type=int, default=64 * 1024)
    p.add_argument("--max-entry-size", type=int, default=None)
    p.add_argument("--max-total-size", type=int, default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("diff", help="compare the contents of two archives")
    p.add_argument("left")
    p.add_argument("right")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("extract", help="safely extract parts to a directory")
    p.add_argument("file")
    p.add_argument("dest")
    p.add_argument("--part", action="append", default=None)
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--max-total-size", type=int, default=None)
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("replace", help="replace or add one part and save")
    p.add_argument("file")
    p.add_argument("part")
    p.add_argument("input")
    p.add_argument("--output", default=None)
    p.add_argument("--stored", action="store_true", help="store without compression")
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("--chunk-size", type=int, default=64 * 1024)
    p.set_defaults(func=cmd_replace)

    return parser


def main(argv=None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError, ZipStreamError) as exc:
        print(f"zipstream: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
