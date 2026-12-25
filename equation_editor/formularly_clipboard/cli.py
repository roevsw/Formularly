"""Command line front end: encode and decode clipboard payload directories."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import formats, html_clip, pngmeta, rtf_clip, svgmeta
from .clipboard import build_flavours, parse_flavours
from .payload import EquationPayload, PayloadError, coerce_payload

_EXTENSION_FLAVOURS = {
    ".png": formats.MIME_PNG,
    ".svg": formats.MIME_SVG,
    ".rtf": formats.MIME_RTF,
    ".html": formats.MIME_HTML,
    ".htm": formats.MIME_HTML,
    ".cfhtml": formats.MIME_HTML,
    ".txt": formats.MIME_PLAIN,
    ".tex": formats.MIME_LATEX,
    ".latex": formats.MIME_LATEX,
    ".json": formats.MIME_JSON,
}

_FLAVOUR_FILES = {
    formats.MIME_JSON: "equation.formularly.json",
    formats.MIME_EDITOR_JSON: "equation.editor.json",
    formats.MIME_HTML: "clipboard.html",
    formats.MIME_RTF: "clipboard.rtf",
    formats.MIME_PNG: "equation.png",
    formats.MIME_SVG: "equation.svg",
    formats.MIME_LATEX: "clipboard.latex",
    formats.MIME_PLAIN: "clipboard.txt",
    formats.MIME_DRAG: "drag.formularly.json",
}


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _err(message: str) -> None:
    """Write a diagnostic as ASCII so plain Windows consoles never fail."""
    safe = str(message).encode("ascii", "backslashreplace").decode("ascii")
    sys.stderr.write(safe + "\n")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _cmd_encode(args: argparse.Namespace) -> int:
    source = Path(args.equation)
    try:
        payload = coerce_payload(source.read_bytes())
    except (OSError, PayloadError) as exc:
        _err("cannot read equation: %s" % exc)
        return 2
    png = Path(args.png).read_bytes() if args.png else None
    svg = Path(args.svg).read_bytes() if args.svg else None
    drag_source = json.loads(args.drag_source) if args.drag_source else None
    flavours = build_flavours(
        payload, png=png, svg=svg, system=args.system,
        include_drag=bool(args.drag), drag_intent=args.intent, drag_source=drag_source)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: Dict[str, Any] = {
        "format": "formularly-clipboard-manifest",
        "version": 1,
        "system": args.system,
        "equation": {
            "id": payload.id, "rev": payload.rev, "kind": payload.kind,
            "sha256": payload.sha256,
        },
        "flavours": {},
    }
    for flavour, data in flavours.items():
        name = _FLAVOUR_FILES.get(flavour) or (flavour.replace("/", "_") + ".bin")
        _write_bytes(out_dir / name, data)
        manifest["flavours"][flavour] = {
            "file": name,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    if (out_dir / "clipboard.html").exists() and formats.MIME_HTML in flavours:
        raw = flavours[formats.MIME_HTML]
        if raw.lstrip().startswith(b"Version:"):
            _write_bytes(out_dir / "clipboard.cfhtml", raw)
            document = html_clip.parse_cf_html(raw, fragment=False)
            _write_bytes(out_dir / "clipboard.html", document.encode("utf-8"))
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=True, sort_keys=True, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    sys.stdout.write(json.dumps({
        "ok": True, "out": str(out_dir), "id": payload.id,
        "flavours": sorted(flavours),
    }, ensure_ascii=True, sort_keys=True) + "\n")
    return 0


def _cmd_decode(args: argparse.Namespace) -> int:
    flavours: Dict[str, bytes] = {}
    try:
        if args.dir:
            base = Path(args.dir)
            manifest_path = base / "manifest.json"
            if manifest_path.exists():
                manifest = _read_json(manifest_path)
                for flavour, entry in (manifest.get("flavours") or {}).items():
                    flavours[flavour] = (base / entry["file"]).read_bytes()
            else:
                for path in sorted(base.iterdir()):
                    if path.is_file():
                        flavour = _EXTENSION_FLAVOURS.get(path.suffix.lower())
                        if flavour and flavour not in flavours:
                            flavours[flavour] = path.read_bytes()
        for item in args.flavour or []:
            if "=" not in item:
                _err("--flavour expects NAME=PATH")
                return 2
            name, _, filename = item.partition("=")
            flavours[name] = Path(filename).read_bytes()
    except OSError as exc:
        _err("cannot read clipboard files: %s" % exc)
        return 2
    parsed = parse_flavours(flavours, platform=args.platform)
    summary = parsed.summary()
    summary["flavours"] = sorted(flavours)
    if args.payload_out and parsed.payload is not None:
        _write_bytes(Path(args.payload_out), parsed.payload.to_json_bytes())
        summary["payloadOut"] = args.payload_out
    sys.stdout.write(json.dumps(summary, ensure_ascii=True, sort_keys=True, indent=2) + "\n")
    return 0 if parsed.payload is not None else 1


def _guess_flavour(data: bytes, suffix: str) -> str:
    if data.startswith(pngmeta.PNG_SIGNATURE):
        return formats.MIME_PNG
    head = data[:512].lstrip()
    if head.startswith(b"{\\rtf"):
        return formats.MIME_RTF
    if head.startswith(b"Version:") or b"<html" in head.lower() or b"<!doctype html" in head.lower():
        return formats.MIME_HTML
    if b"<svg" in head.lower():
        return formats.MIME_SVG
    return _EXTENSION_FLAVOURS.get(suffix.lower(), formats.MIME_JSON)


def _cmd_inspect(args: argparse.Namespace) -> int:
    path = Path(args.file)
    try:
        data = path.read_bytes()
    except OSError as exc:
        _err("cannot read file: %s" % exc)
        return 2
    flavour = args.flavour or _guess_flavour(data, path.suffix)
    parsed = parse_flavours({flavour: data})
    report: Dict[str, Any] = {"file": str(path), "container": flavour}
    report.update(parsed.summary())
    if flavour == formats.MIME_PNG:
        try:
            report["png"] = pngmeta.png_info(data)
        except pngmeta.PngFormatError as exc:
            report["pngError"] = str(exc)
    if flavour == formats.MIME_SVG:
        try:
            report["svg"] = svgmeta.svg_dimensions(data)
        except svgmeta.SvgFormatError as exc:
            report["svgError"] = str(exc)
    sys.stdout.write(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2) + "\n")
    return 0 if parsed.payload is not None else 1


def _cmd_validate(args: argparse.Namespace) -> int:
    path = Path(args.file)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=True) + "\n")
        return 1
    try:
        payload: EquationPayload = coerce_payload(raw, strict=True)
    except PayloadError as exc:
        issues = exc.issues or [{"code": "invalid", "path": "", "message": str(exc)}]
        sys.stdout.write(json.dumps({"ok": False, "issues": issues},
                                    ensure_ascii=True, sort_keys=True, indent=2) + "\n")
        return 1
    issues = payload.issues()
    sys.stdout.write(json.dumps({
        "ok": not issues, "id": payload.id, "rev": payload.rev,
        "kind": payload.kind, "sha256": payload.sha256, "issues": issues,
    }, ensure_ascii=True, sort_keys=True, indent=2) + "\n")
    return 0 if not issues else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="formularly-clipboard",
        description="Build and read Formularly equation clipboard flavours.")
    sub = parser.add_subparsers(dest="command", required=True)

    enc = sub.add_parser("encode", help="write every clipboard flavour for an equation file")
    enc.add_argument("equation", help="payload JSON, .eqe document or bare AST JSON")
    enc.add_argument("--out", required=True, help="output directory")
    enc.add_argument("--png", help="rendered PNG fallback")
    enc.add_argument("--svg", help="rendered SVG picture")
    enc.add_argument("--system", default="web", choices=["web", "windows", "macos", "linux"])
    enc.add_argument("--drag", action="store_true", help="also write a drag descriptor flavour")
    enc.add_argument("--intent", default="copy", choices=["copy", "move"])
    enc.add_argument("--drag-source", help="JSON object describing the drag source")
    enc.set_defaults(func=_cmd_encode)

    dec = sub.add_parser("decode", help="recover the equation from clipboard files")
    dec.add_argument("--dir", help="directory written by encode")
    dec.add_argument("--flavour", action="append", metavar="NAME=PATH",
                     help="explicit flavour file (repeatable)")
    dec.add_argument("--platform", choices=["web", "windows", "macos", "linux"])
    dec.add_argument("--payload-out", help="write the recovered canonical payload here")
    dec.set_defaults(func=_cmd_decode)

    ins = sub.add_parser("inspect", help="show what an equation file or picture contains")
    ins.add_argument("file")
    ins.add_argument("--flavour", help="force the container flavour")
    ins.set_defaults(func=_cmd_inspect)

    val = sub.add_parser("validate", help="check a payload file against the format rules")
    val.add_argument("file")
    val.set_defaults(func=_cmd_validate)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
