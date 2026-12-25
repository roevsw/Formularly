"""Command line interface for Formularly equation pictures.

Examples:
    python -m eqpic render --record examples/quadratic-formula.eqe -o out/quadratic
    python -m eqpic render --ast equation.json --dpi 600 -o out/eq
    python -m eqpic render --latex "x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}" -o out/eq
    python -m eqpic extract out/quadratic.png
    python -m eqpic reconcile presentation.docx --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from .extract import (
    payload_from_bytes,
    reconcile_package,
    scan_package,
)
from .picture import render_picture
from .schema import PayloadError, canonical_json


def _read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _load_json(path: str) -> Any:
    return json.loads(_read_text(path))


def _render_from_args(args: argparse.Namespace) -> int:
    record: Optional[Dict[str, Any]] = None
    ast = None
    latex = args.latex
    if args.record:
        record = _load_json(args.record)
        if isinstance(record, dict) and isinstance(record.get("equations"), list):
            record = record["equations"][0] if record["equations"] else {}
        if isinstance(record, dict) and record.get("ast") is None and record.get("latex") is None:
            # A plain AST document is accepted as --record too.
            ast = record
            record = None
    if args.ast:
        text = args.ast.strip()
        if text.startswith("{"):
            ast = json.loads(text)
        else:
            ast = _load_json(text)
    if latex and Path(latex).is_file():
        latex = _read_text(latex).strip()
        if latex.startswith("$$") and latex.endswith("$$"):
            latex = latex[2:-2].strip()
        elif latex.startswith("$") and latex.endswith("$"):
            latex = latex[1:-1].strip()
    omml = _read_text(args.omml) if args.omml else None
    mathml = _read_text(args.mathml) if args.mathml else None

    pic = render_picture(
        ast=ast, latex=latex, omml=omml, mathml=mathml, record=record,
        id=args.id, rev=args.rev, kind=args.kind,
        font_size_pt=args.font_size, dpi=args.dpi, color=args.color,
        padding_em=args.padding, background=args.background,
        make_png=not args.no_png, make_svg=not args.no_svg,
        supersample=args.supersample,
    )
    out = Path(args.output)
    if out.suffix.lower() in (".svg", ".png"):
        stem = out.with_suffix("")
        explicit = out.suffix.lower()
    else:
        stem = out
        explicit = None
    written = []
    if pic.svg and (explicit in (None, ".svg")):
        svg_path = out if explicit == ".svg" else stem.with_suffix(".svg")
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_bytes(pic.svg)
        written.append(str(svg_path))
    if pic.png and (explicit in (None, ".png")):
        png_path = out if explicit == ".png" else stem.with_suffix(".png")
        png_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.write_bytes(pic.png)
        written.append(str(png_path))
    summary = pic.summary()
    summary["wrote"] = written
    summary["sha256"] = pic.payload.sha256
    summary["ast_sha256"] = pic.payload.ast_sha256
    print(canonical_json(summary) if args.json_compact else json.dumps(summary, indent=2))
    return 0


def _extract_from_args(args: argparse.Namespace) -> int:
    source = Path(args.input)
    raw = source.read_bytes()
    scan = scan_package(raw) if raw.startswith(b"PK\x03\x04") else None
    if scan is not None:
        out: Any = scan.to_dict()
        if args.reconcile:
            out = reconcile_package(raw).to_dict()
        print(json.dumps(out, indent=2))
        return 0
    try:
        payload = payload_from_bytes(raw)
    except PayloadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(payload.to_json() if args.compact else json.dumps(payload.to_dict(), indent=2))
    return 0


def _reconcile_from_args(args: argparse.Namespace) -> int:
    report = reconcile_package(args.package)
    data = report.to_dict()
    print(canonical_json(data) if args.compact else json.dumps(data, indent=2))
    if args.check and not report.ok:
        return 1
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="eqpic", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("render", help="render an equation to SVG and PNG")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--ast", help="AST JSON file or inline JSON")
    src.add_argument("--latex", help="LaTeX string or file")
    src.add_argument("--omml", help="OMML XML file")
    src.add_argument("--mathml", help="MathML XML file")
    src.add_argument("--record", help="equation record JSON (.eqe or customXml export)")
    p.add_argument("-o", "--output", required=True, help="output stem or .svg/.png path")
    p.add_argument("--dpi", type=int, default=600)
    p.add_argument("--font-size", type=float, default=12.0)
    p.add_argument("--color", default="#000000")
    p.add_argument("--padding", type=float, default=0.0)
    p.add_argument("--background", default=None)
    p.add_argument("--kind", choices=("inline", "display"), default=None)
    p.add_argument("--id", default=None)
    p.add_argument("--rev", type=int, default=None)
    p.add_argument("--supersample", type=int, default=4)
    p.add_argument("--no-png", action="store_true")
    p.add_argument("--no-svg", action="store_true")
    p.add_argument("--json-compact", action="store_true")
    p.set_defaults(func=_render_from_args)

    p = sub.add_parser("extract", help="extract payload(s) from a picture or package")
    p.add_argument("input")
    p.add_argument("--reconcile", action="store_true")
    p.add_argument("--compact", action="store_true")
    p.set_defaults(func=_extract_from_args)

    p = sub.add_parser("reconcile", help="reconcile picture payloads with stored records")
    p.add_argument("package")
    p.add_argument("--compact", action="store_true")
    p.add_argument("--check", action="store_true", help="exit 1 on conflicts")
    p.set_defaults(func=_reconcile_from_args)

    args = ap.parse_args(argv)
    return args.func(args)
