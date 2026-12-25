"""Command line front-end for the local equation library."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .errors import LibraryError
from .http_api import LibraryHTTP, make_library_server
from .store import EquationLibrary, default_library_dir


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _print_json(value: Any) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()


def _fail(message: str, code: str = "invalid_input") -> int:
    sys.stderr.write(json.dumps({"ok": False, "error": message, "code": code}, ensure_ascii=False) + "\n")
    sys.stderr.flush()
    return 1


def _read_json_file(path: str) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(path).read_text(encoding="utf-8")
    return json.loads(raw)


def _record_from_args(args: argparse.Namespace) -> Dict[str, Any]:
    file_name = getattr(args, "file", None)
    if file_name:
        value = _read_json_file(file_name)
        if not isinstance(value, dict):
            raise ValueError("Equation file must contain a JSON object")
        record = dict(value)
    else:
        latex = getattr(args, "latex", None)
        if latex is None:
            raise ValueError("Provide --file or --latex")
        record = {"latex": latex}
    if getattr(args, "id", None) is not None:
        record["id"] = args.id
    if getattr(args, "latex", None) is not None:
        record["latex"] = args.latex
    for name in ("title", "category", "description", "kind", "source"):
        value = getattr(args, name, None)
        if value is not None:
            record[name] = value
    tags = getattr(args, "tag", None)
    if tags:
        record["tags"] = list(tags)
    return record


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eq_library",
        description="Formularly local equation library: revisions, search, ETags and leases.",
    )
    parser.add_argument(
        "--library-dir",
        default=None,
        help="Library root directory (defaults to $FORMULARLY_LIBRARY_DIR or the per-user data folder).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Create the library layout and format marker.")

    p = sub.add_parser("list", help="List equations.")
    p.add_argument("--query", "-q", default=None)
    p.add_argument("--category", default=None)
    p.add_argument("--tag", default=None)
    p.add_argument("--kind", default=None)
    p.add_argument("--source", default=None)
    p.add_argument("--sort", default="updated")
    p.add_argument("--order", choices=["asc", "desc"], default=None)
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--full", action="store_true")

    p = sub.add_parser("show", help="Show one equation (optionally a historical revision).")
    p.add_argument("id")
    p.add_argument("--rev", type=int, default=None)
    p.add_argument("--record", action="store_true", help="Print only EquationRecord fields.")

    p = sub.add_parser("search", help="Search title, tags, description, LaTeX and AST text.")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--full", action="store_true")

    p = sub.add_parser("create", help="Create an equation from a JSON file or LaTeX.")
    p.add_argument("--file", "-f", default=None, help="JSON file with the record, or - for stdin.")
    p.add_argument("--latex", default=None)
    p.add_argument("--id", default=None)
    p.add_argument("--title", default=None)
    p.add_argument("--category", default=None)
    p.add_argument("--description", default=None)
    p.add_argument("--kind", default=None)
    p.add_argument("--source", default=None)
    p.add_argument("--tag", action="append", default=None)

    p = sub.add_parser("put", help="Save a new revision using the current ETag.")
    p.add_argument("id")
    p.add_argument("--file", "-f", required=True, help="JSON file with the record, or - for stdin.")
    p.add_argument("--if-match", default=None)
    p.add_argument("--lease", default=None)

    p = sub.add_parser("delete", help="Move an equation to the trash.")
    p.add_argument("id")
    p.add_argument("--if-match", default=None)
    p.add_argument("--lease", default=None)

    p = sub.add_parser("history", help="List the revisions of an equation.")
    p.add_argument("id")

    p = sub.add_parser("verify", help="Recompute stored hashes and report mismatches.")
    p.add_argument("id", nargs="?", default=None)

    p = sub.add_parser("resolve", help="Resolve an id or JSON reference and check its ETag/hash.")
    p.add_argument("reference")
    p.add_argument("--rev", type=int, default=None)
    p.add_argument("--etag", default=None)
    p.add_argument("--content-hash", default=None)

    p = sub.add_parser("restore", help="Restore a historical revision as a new revision.")
    p.add_argument("id")
    p.add_argument("--rev", type=int, required=True)
    p.add_argument("--if-match", default=None)
    p.add_argument("--lease", default=None)

    p = sub.add_parser("lease-acquire", help="Acquire an edit lease for an equation.")
    p.add_argument("id")
    p.add_argument("--owner", required=True)
    p.add_argument("--ttl", type=float, default=300.0)

    p = sub.add_parser("lease-status", help="Show the active lease for an equation.")
    p.add_argument("id")

    p = sub.add_parser("lease-renew", help="Extend an edit lease.")
    p.add_argument("id")
    p.add_argument("--token", required=True)
    p.add_argument("--ttl", type=float, default=None)

    p = sub.add_parser("lease-release", help="Release an edit lease.")
    p.add_argument("id")
    p.add_argument("--token", default=None)
    p.add_argument("--owner", default=None)

    p = sub.add_parser("import-json", help="Import an equations.json shaped file.")
    p.add_argument("path")
    p.add_argument("--replace", action="store_true", help="Overwrite existing equations with the same id.")

    p = sub.add_parser("export-json", help="Export the library in equations.json shape.")
    p.add_argument("--output", "-o", default=None)

    sub.add_parser("categories", help="List categories with counts.")
    sub.add_parser("tags", help="List tags with counts.")
    sub.add_parser("stats", help="Show library and preview cache statistics.")

    p = sub.add_parser("cache-stats", help="Show preview cache statistics.")
    p = sub.add_parser("cache-prune", help="Remove cached previews by size or age.")
    p.add_argument("--max-bytes", type=int, default=None)
    p.add_argument("--max-age", type=float, default=None)

    p = sub.add_parser("serve", help="Serve the app and the library API.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--quiet", action="store_true")

    return parser


def run(args: argparse.Namespace) -> int:
    root = Path(args.library_dir).expanduser() if args.library_dir else default_library_dir()
    library = EquationLibrary(root)
    cmd = args.command

    if cmd == "init":
        _print_json({"ok": True, "root": str(library.root), "format": library.stats()["format"]})
        return 0
    if cmd == "list":
        result = library.list(
            q=args.query,
            category=args.category,
            tag=args.tag,
            kind=args.kind,
            source=args.source,
            sort=args.sort,
            order=args.order,
            limit=args.limit,
            offset=args.offset,
            full=args.full,
        )
        result["ok"] = True
        _print_json(result)
        return 0
    if cmd == "show":
        snapshot = library.get(args.id, args.rev)
        if args.record:
            from .store import to_equation_record

            snapshot = to_equation_record(snapshot)
        _print_json({"ok": True, "equation": snapshot})
        return 0
    if cmd == "search":
        result = library.search(args.query, limit=args.limit, offset=args.offset, full=args.full)
        result["ok"] = True
        _print_json(result)
        return 0
    if cmd == "create":
        record = _record_from_args(args)
        snapshot = library.create(record)
        _print_json({"ok": True, "equation": snapshot, "etag": snapshot["etag"]})
        return 0
    if cmd == "put":
        record = _read_json_file(args.file)
        snapshot = library.put(args.id, record, if_match=args.if_match, lease=args.lease)
        _print_json({"ok": True, "equation": snapshot, "etag": snapshot["etag"]})
        return 0
    if cmd == "delete":
        result = library.delete(args.id, if_match=args.if_match, lease=args.lease)
        _print_json(result)
        return 0
    if cmd == "history":
        revisions = library.history(args.id)
        _print_json({"ok": True, "id": args.id, "revisions": revisions})
        return 0
    if cmd == "verify":
        result = library.verify(args.id)
        _print_json(result)
        return 0 if result.get("ok") else 1
    if cmd == "resolve":
        raw = args.reference
        if raw.strip().startswith("{"):
            reference = json.loads(raw)
        else:
            reference = {"id": raw}
        if args.rev is not None:
            reference["rev"] = args.rev
        if args.etag is not None:
            reference["etag"] = args.etag
        if args.content_hash is not None:
            reference["content_hash"] = args.content_hash
        snapshot = library.resolve(reference)
        _print_json({"ok": True, "equation": snapshot, "etag": snapshot["etag"]})
        return 0
    if cmd == "restore":
        snapshot = library.restore(args.id, args.rev, if_match=args.if_match, lease=args.lease)
        _print_json({"ok": True, "equation": snapshot, "etag": snapshot["etag"]})
        return 0
    if cmd == "lease-acquire":
        lease = library.acquire_lease(args.id, args.owner, args.ttl)
        _print_json({"ok": True, "lease": lease, "token": lease["token"]})
        return 0
    if cmd == "lease-status":
        status = library.lease_status(args.id)
        status["ok"] = True
        _print_json(status)
        return 0
    if cmd == "lease-renew":
        lease = library.renew_lease(args.id, args.token, args.ttl)
        _print_json({"ok": True, "lease": lease, "token": lease["token"]})
        return 0
    if cmd == "lease-release":
        result = library.release_lease(args.id, token=args.token, owner=args.owner)
        result["ok"] = True
        _print_json(result)
        return 0
    if cmd == "import-json":
        result = library.import_equations_json(args.path, replace=args.replace)
        _print_json(result)
        return 0 if result.get("ok") else 1
    if cmd == "export-json":
        document = library.export_equations_json(args.output)
        if args.output:
            _print_json({"ok": True, "output": str(Path(args.output)), "count": document["count"]})
        else:
            _print_json(document)
        return 0
    if cmd == "categories":
        _print_json({"ok": True, "categories": library.categories()})
        return 0
    if cmd == "tags":
        _print_json({"ok": True, "tags": library.tags()})
        return 0
    if cmd == "stats":
        payload = {"ok": True, "library": library.stats()}
        _print_json(payload)
        return 0
    if cmd == "cache-stats":
        payload = {"ok": True}
        payload.update(library.previews.stats())
        _print_json(payload)
        return 0
    if cmd == "cache-prune":
        result = library.previews.prune(max_bytes=args.max_bytes, max_age=args.max_age)
        result["ok"] = True
        _print_json(result)
        return 0
    if cmd == "serve":
        server = make_library_server(LibraryHTTP(library), host=args.host, port=args.port, quiet=args.quiet)
        host, port = server.server_address[:2]
        sys.stdout.write("Formularly equation library -> http://%s:%d/api/library/health\n" % (host, port))
        sys.stdout.flush()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    return _fail("Unknown command: %s" % cmd)


def main(argv: Optional[List[str]] = None) -> int:
    _configure_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except LibraryError as exc:
        sys.stderr.write(json.dumps(exc.to_dict(), ensure_ascii=False) + "\n")
        sys.stderr.flush()
        return 1
    except (ValueError, json.JSONDecodeError) as exc:
        return _fail(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
