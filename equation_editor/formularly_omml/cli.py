"""Command line interface for Formularly OMML interop."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from .astmodel import OwnEquationObject, validate_ast
from .convert import (
    ConversionOptions, convert_document_to_report, omml_to_own_object,
    own_object_to_omml,
)
from .legacy import scan_report
from .omml_emit import validate_omml
from .omml_parse import omml_to_ast
from .opc import Package
from .store import collect_own_objects, parse_store
from .to_word import convert_own_document_to_omml


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _write_text(path: Optional[str], text: str) -> None:
    if path:
        Path(path).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")


def _print_json(obj: Any) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def cmd_scan(args: argparse.Namespace) -> int:
    report = scan_report(args.file, include_deleted=args.include_deleted)
    if args.json:
        _print_json(report)
    else:
        print(f"{args.file}: {report['format']}, {report['count']} legacy equation(s) "
              f"({report['display']} display, {report['inline']} inline), "
              f"{report['store_records']} stored record(s)")
        for eq in report["equations"]:
            print(f"  {eq['eq_id'] or '(new)'} [{eq['kind']}] {eq['part']} "
                  f"anchor={eq['anchor'].get('type')} {eq['latex']}")
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    src = Path(args.file)
    out = args.out
    if args.in_place:
        out = str(src)
    elif not out:
        out = str(src.with_name(src.stem + ".formularly" + src.suffix))
    opts = ConversionOptions(
        prefer_stored_ast=not args.prefer_omml,
        unwrap_sdt=not args.keep_sdt,
        center_display=not args.no_center_display,
        font_size_pt=args.font_size,
        pptx_font_size_pt=args.pptx_font_size,
        include_deleted=args.include_deleted,
    )
    report = convert_document_to_report(str(src), output=out, options=opts)
    if args.json:
        _print_json(report)
    else:
        print(f"{args.file}: converted {report['converted']} equation(s) -> {out}")
        if report.get("store_part"):
            print(f"  store: {report['store_part']}"
                  + (" (created)" if report.get("store_created") else ""))
        for w in report.get("warnings", []):
            print(f"  warning: {w}")
    return 0 if report.get("ok") else 1


def _load_equation_json(text: str) -> OwnEquationObject:
    obj = json.loads(text)
    if isinstance(obj, dict) and obj.get("type") == "math":
        return OwnEquationObject.from_ast(obj)
    if isinstance(obj, dict) and "equation" in obj and isinstance(obj["equation"], dict):
        obj = obj["equation"]
    return OwnEquationObject.from_dict(obj)


def cmd_to_omml(args: argparse.Namespace) -> int:
    if args.json_file:
        obj = _load_equation_json(_read_text(args.json_file))
    elif args.payload:
        obj = _load_equation_json(args.payload)
    else:
        raise SystemExit("provide a payload JSON file")
    display = True if args.display else (False if args.inline else None)
    report = own_object_to_omml(obj, display=display)
    if args.out:
        _write_text(args.out, report["omml"])
    if args.json:
        _print_json(report)
    elif not args.out:
        _write_text(None, report["omml"])
    else:
        print(f"wrote {args.out}: ok={report['ok']} lossy={report['lossy']}")
    return 0 if report["ok"] else 1


def cmd_from_omml(args: argparse.Namespace) -> int:
    text = _read_text(args.file)
    el = __import__("xml.etree.ElementTree", fromlist=["fromstring"]).fromstring(text)
    obj, report = omml_to_own_object(el, kind=args.kind, eq_id=args.eq_id)
    payload = obj.to_dict()
    out_text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out:
        _write_text(args.out, out_text)
    else:
        _write_text(None, out_text)
    if args.json:
        _print_json({"id": obj.id, "kind": obj.kind, "ast_source": report.get("ast_source"),
                     "matches_omml": report.get("matches_omml"),
                     "unknown": report.get("unknown", [])})
    return 0


def cmd_convert_to_word(args: argparse.Namespace) -> int:
    src = Path(args.file)
    out = args.out
    if args.in_place:
        out = str(src)
    elif not out:
        out = str(src.with_name(src.stem + ".word" + src.suffix))
    report = convert_own_document_to_omml(str(src), output=out)
    report = dict(report)
    report.pop("data", None)
    if args.json:
        _print_json(report)
    else:
        print(f"{args.file}: converted {report['converted']} own equation(s) to Word equations -> {out}")
        for w in report.get("warnings", []):
            print(f"  warning: {w}")
    return 0 if report.get("ok") else 1


def cmd_inspect(args: argparse.Namespace) -> int:
    pkg = Package(args.file)
    kind = pkg.kind()
    store = parse_store(pkg)
    own = collect_own_objects(pkg)
    legacy = scan_report(pkg)
    info = {
        "file": args.file,
        "format": kind,
        "store_part": store.get("part"),
        "store_records": len(store["records"]),
        "own_objects": [
            {"id": o.id, "kind": o.kind, "revision": o.revision, "source": o.source,
             "nodes": len(o.ast.get("children") or []), "latex": o.latex_text(),
             "valid": o.validate()["ok"]}
            for o in own
        ],
        "legacy_equations": legacy["count"],
        "legacy": [
            {"part": e["part"], "kind": e["kind"], "eq_id": e["eq_id"],
             "anchor": e["anchor"].get("type"), "latex": e["latex"]}
            for e in legacy["equations"]
        ],
    }
    _print_json(info)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if path.suffix.lower() in (".docx", ".pptx"):
        pkg = Package(str(path))
        own = collect_own_objects(pkg)
        errors = []
        for obj in own:
            res = obj.validate()
            if not res["ok"]:
                errors.extend(f"{obj.id}: {e}" for e in res["errors"])
        legacy = scan_report(pkg)
        result = {
            "ok": not errors and legacy["count"] == 0,
            "format": pkg.kind(),
            "own_objects": len(own),
            "legacy_equations": legacy["count"],
            "errors": errors,
        }
        _print_json(result)
        return 0 if result["ok"] else 1
    xml = _read_text(str(path))
    result = validate_omml(xml, strict=args.strict)
    _print_json(result)
    return 0 if result["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="formularly-omml",
                                 description="Convert, validate and inspect Formularly equation OMML.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="list legacy OMML equations in a .docx/.pptx")
    s.add_argument("file")
    s.add_argument("--json", action="store_true")
    s.add_argument("--include-deleted", action="store_true")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("convert", help="convert legacy OMML equations to Formularly objects")
    s.add_argument("file")
    s.add_argument("--out", default=None)
    s.add_argument("--in-place", action="store_true")
    s.add_argument("--font-size", type=float, default=12.0)
    s.add_argument("--pptx-font-size", type=float, default=24.0)
    s.add_argument("--prefer-omml", action="store_true",
                   help="use the OMML content when a stored AST differs")
    s.add_argument("--keep-sdt", action="store_true",
                   help="do not unwrap legacy equation content controls")
    s.add_argument("--no-center-display", action="store_true")
    s.add_argument("--include-deleted", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_convert)

    s = sub.add_parser("to-omml", help="emit clean OMML for an own equation payload")
    s.add_argument("json_file", nargs="?")
    s.add_argument("--payload", default=None)
    s.add_argument("--out", default=None)
    s.add_argument("--display", action="store_true")
    s.add_argument("--inline", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_to_omml)

    s = sub.add_parser("from-omml", help="convert one OMML XML file to an own equation payload")
    s.add_argument("file")
    s.add_argument("--out", default=None)
    s.add_argument("--id", dest="eq_id", default=None)
    s.add_argument("--kind", choices=["display", "inline"], default=None)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_from_omml)

    s = sub.add_parser("convert-to-word", help="replace own equation pictures with native OMML")
    s.add_argument("file")
    s.add_argument("--out", default=None)
    s.add_argument("--in-place", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_convert_to_word)

    s = sub.add_parser("inspect", help="inspect a converted .docx/.pptx package")
    s.add_argument("file")
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("validate", help="validate an OMML XML file or converted package")
    s.add_argument("file")
    s.add_argument("--strict", action="store_true")
    s.set_defaults(func=cmd_validate)

    # ``to-omml file.json`` positional handling: argparse puts it in json_file.
    return ap


def main(argv: Optional[list] = None) -> int:
    _configure_stdio()
    ap = build_parser()
    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
