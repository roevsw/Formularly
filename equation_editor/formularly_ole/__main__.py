"""Command line access to Formularly equation objects.

    python -m formularly_ole inspect equation.bin
    python -m formularly_ole extract equation.bin --json record.json --preview eq.png
    python -m formularly_ole build record.json --preview eq.png --out equation.bin
    python -m formularly_ole scan document.docx
    python -m formularly_ole verify equation.bin
"""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from . import cfb
from . import embed
from . import oleobject as oo

_PR_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _print_json(value: Any) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    try:
        sys.stdout.write(text + "\n")
    except UnicodeEncodeError:
        # Consoles with a legacy code page still get valid JSON.
        sys.stdout.write(json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True) + "\n")


def _read_record(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise SystemExit("record file must contain a JSON object")
    if "id" not in data and "ast" in data:
        # Accept a bare equation document (ast + latex + metadata) as well.
        record: Dict[str, Any] = {
            "id": oo.new_equation_id(),
            "kind": data.get("kind") or ("display" if data.get("style") == "display"
                                         else (data.get("ast") or {}).get("style", "display")),
            "rev": 1,
            "ast": data.get("ast") or {},
            "latex": data.get("latex"),
            "source": "import",
        }
        if isinstance(data.get("preferences"), dict):
            record["style"] = data["preferences"]
        return record
    return data


def _parse_render(text: Optional[str]) -> Optional[Dict[str, float]]:
    if not text:
        return None
    parts = [part.strip() for part in text.split(",")]
    if len(parts) != 3:
        raise SystemExit("--render takes width,height,baseline in points")
    try:
        width, height, baseline = (float(part) for part in parts)
    except ValueError as exc:
        raise SystemExit("--render values must be numbers") from exc
    return {"width_pt": width, "height_pt": height, "baseline_pt": baseline}


def _cmd_inspect(args: argparse.Namespace) -> int:
    data = Path(args.file).read_bytes()
    _print_json(oo.probe_equation_object(data))
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    obj = oo.parse_equation_object(Path(args.file).read_bytes())
    wrote: List[str] = []
    if args.json:
        text = oo.canonical_json(obj.payload)
        Path(args.json).write_text(text + "\n", encoding="utf-8")
        wrote.append(args.json)
    if args.preview:
        if obj.preview is None:
            raise SystemExit("equation object has no preview picture")
        Path(args.preview).write_bytes(obj.preview)
        wrote.append(args.preview)
    summary = {"id": obj.id, "rev": obj.rev, "kind": obj.kind,
               "preview_kind": obj.preview_kind or None, "wrote": wrote}
    _print_json(summary)
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    record = _read_record(Path(args.record))
    preview = Path(args.preview).read_bytes() if args.preview else None
    render = _parse_render(args.render)
    if preview is not None and render is None and args.width is not None:
        render = {"width_pt": float(args.width), "height_pt": float(args.height),
                  "baseline_pt": float(args.baseline)}
    blob = oo.build_equation_object(record, preview=preview, render=render,
                                    version=int(args.version))
    out = Path(args.out) if args.out else Path(record.get("id", "equation") + ".bin")
    out.write_bytes(blob)
    _print_json({"wrote": str(out), "bytes": len(blob), "id": record.get("id"),
                 "streams": list(cfb.read_cfb(blob).list_streams())})
    return 0


def _scan_package(path: Path) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        referenced: Dict[str, str] = {}
        for name in sorted(names):
            if not name.endswith(".rels"):
                continue
            source = embed.rels_source_part(name)
            if source is None:
                continue
            try:
                root = ET.fromstring(archive.read(name))
            except ET.ParseError:
                continue
            for rel in root.findall("{%s}Relationship" % _PR_NS):
                target = rel.get("Target", "")
                if rel.get("TargetMode") == "External":
                    continue
                resolved = embed.resolve_target(source, target)
                if rel.get("Type") == embed.RT_OLE_OBJECT:
                    referenced[resolved] = source
        for name in sorted(names):
            if not name.lower().endswith((".bin", ".ole")):
                continue
            data = archive.read(name)
            if not oo.is_formularly_object(data):
                continue
            info = oo.probe_equation_object(data)
            info["part"] = name
            info["referenced_by"] = referenced.get(name)
            results.append(info)
    return results


def _cmd_scan(args: argparse.Namespace) -> int:
    matches = _scan_package(Path(args.file))
    _print_json({"package": args.file, "objects": matches})
    return 0


def _verify_object(data: bytes) -> Dict[str, Any]:
    container = cfb.read_cfb(data)
    report = container.validate(strict=True)
    obj = oo.parse_equation_object(data)
    return {"ok": not report["errors"] and not report["warnings"],
            "id": obj.id, "rev": obj.rev, "kind": obj.kind,
            "progid": obj.progid, "clsid": obj.clsid,
            "streams": list(obj.stream_names),
            "errors": report["errors"], "warnings": report["warnings"]}


def _cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.file)
    data = path.read_bytes()
    if data[:2] == b"PK":
        report = _verify_package(path)
        _print_json(report)
        return 0 if report["ok"] else 1
    report = _verify_object(data)
    _print_json(report)
    return 0 if report["ok"] else 1


def _verify_package(path: Path) -> Dict[str, Any]:
    objects: List[Dict[str, Any]] = []
    all_ok = True
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if not name.lower().endswith((".bin", ".ole")):
                continue
            data = archive.read(name)
            if not oo.is_formularly_object(data):
                continue
            try:
                report = _verify_object(data)
            except (oo.EquationObjectError, cfb.CFBError) as exc:
                report = {"ok": False, "errors": [str(exc)], "warnings": []}
            report["part"] = name
            objects.append(report)
            all_ok = all_ok and report["ok"]
    return {"ok": bool(objects) and all_ok, "package": str(path), "objects": objects}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="formularly_ole",
                                     description="Formularly embedded equation objects")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="print a summary of a .bin equation object")
    p.add_argument("file")
    p.set_defaults(func=_cmd_inspect)

    p = sub.add_parser("extract", help="extract the JSON payload and preview picture")
    p.add_argument("file")
    p.add_argument("--json", metavar="PATH", help="write the payload JSON")
    p.add_argument("--preview", metavar="PATH", help="write the preview picture")
    p.set_defaults(func=_cmd_extract)

    p = sub.add_parser("build", help="build a .bin equation object from a JSON record")
    p.add_argument("record", help="equation record JSON (or a bare AST document)")
    p.add_argument("--preview", metavar="PATH", help="preview picture (PNG, SVG, WMF, EMF)")
    p.add_argument("--render", metavar="W,H,B", help="width,height,baseline in points")
    p.add_argument("--width", type=float, help=argparse.SUPPRESS)
    p.add_argument("--height", type=float, help=argparse.SUPPRESS)
    p.add_argument("--baseline", type=float, help=argparse.SUPPRESS)
    p.add_argument("--version", choices=("3", "4"), default="3")
    p.add_argument("--out", metavar="PATH")
    p.set_defaults(func=_cmd_build)

    p = sub.add_parser("scan", help="list Formularly equation objects in a .docx/.pptx")
    p.add_argument("file")
    p.set_defaults(func=_cmd_scan)

    p = sub.add_parser("verify", help="check an equation object and its preview hash")
    p.add_argument("file")
    p.set_defaults(func=_cmd_verify)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (oo.EquationObjectError, cfb.CFBError, KeyError, ValueError, OSError) as exc:
        message = "error: %s\n" % (exc,)
        try:
            sys.stderr.write(message)
        except UnicodeEncodeError:
            sys.stderr.write(message.encode("ascii", "backslashreplace").decode("ascii"))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
