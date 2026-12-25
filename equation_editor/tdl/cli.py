"""Command-line interface for the TDL translator interpreter."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .ast_adapter import equation_from_source, equation_to_source
from .engine import TDLTranslator
from .parser import TDLError, TDLParseError, TDLUnsupportedError, inspect_tdl, load_tdl_file

DESCRIPTION = """Translate an equation with a user-supplied TDL output translator,
or convert between equation JSON, LaTeX and MathML."""

EPILOG = """Examples:
  python -m equation_editor.tdl --tdl translator.tdl --from latex --input "x^2+1"
  python -m equation_editor.tdl --tdl translator.tdl --from ast --input equation.json
  python -m equation_editor.tdl --from latex --to mathml --input "\\frac{a}{b}"
  python -m equation_editor.tdl --tdl translator.tdl --inspect
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="equation_editor.tdl", description=DESCRIPTION, epilog=EPILOG,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input_positional", nargs="?", help="equation source or file (same as --input)")
    parser.add_argument("--tdl", help="translator file to read (never bundled with the app)")
    parser.add_argument("--from", dest="source_format", default="latex",
                        choices=["latex", "tex", "mathml", "mml", "ast", "json", "eqe", "text"],
                        help="input format (default: latex)")
    parser.add_argument("--to", dest="target_format", default=None,
                        choices=["text", "latex", "tex", "mathml", "mml", "ast", "json", "eqe"],
                        help="target format")
    parser.add_argument("--input", help="equation source, or '-' for standard input")
    parser.add_argument("--output", help="write the result to a file instead of standard output")
    parser.add_argument("--inline", action="store_true", help="treat the equation as inline")
    parser.add_argument("--eqn-data", dest="eqn_data", default=None,
                        help="value exposed to the translator as the equation data placeholder")
    parser.add_argument("--inspect", action="store_true", help="print translator metadata")
    parser.add_argument("--list-rules", action="store_true", help="print translator rule keys")
    parser.add_argument("--json", dest="json_output", action="store_true", help="wrap the result in JSON")
    parser.add_argument("--quiet", action="store_true", help="do not print translation warnings")
    return parser


def _read_input(spec: Optional[str]) -> str:
    if spec is None:
        return ""
    if spec == "-":
        return sys.stdin.read()
    path = Path(spec)
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    except OSError:
        pass
    return spec


def _write_output(text: str, output_path: Optional[str]) -> None:
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        return
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    input_spec = args.input if args.input is not None else args.input_positional
    try:
        if args.inspect or args.list_rules:
            if not args.tdl:
                parser.error("--inspect and --list-rules need --tdl")
            document = load_tdl_file(args.tdl)
            info = inspect_tdl(document)
            if args.json_output:
                _write_output(json.dumps(info, ensure_ascii=False, indent=2), args.output)
            elif args.list_rules:
                _write_output("\n".join(info["rules"]), args.output)
            else:
                header = info["header"] or {}
                lines = [
                    f"Title: {header.get('title', '')}",
                    f"Description: {header.get('description', '')}",
                    f"Version: {header.get('version', '')}",
                    f"Sources: {', '.join(info['sources'])}",
                    f"Variables: {len(info['variables'])}",
                    f"Rules: {len(info['rules'])}",
                    f"Escape character: {info['settings'].get('escchar', '')}",
                    f"Separator: {info['settings'].get('sepchar', '')}",
                    f"Variable delimiters: {info['settings'].get('vardelims', '')}",
                ]
                _write_output("\n".join(lines), args.output)
            return 0

        raw = _read_input(input_spec)
        doc = equation_from_source(raw, args.source_format, {"inline": args.inline})

        warnings: List[Dict[str, Any]] = []
        translator_meta: Optional[Dict[str, Any]] = None
        if args.tdl:
            if args.target_format not in (None, "text"):
                parser.error("--tdl produces translator text; do not combine it with --to " + args.target_format)
            document = load_tdl_file(args.tdl)
            translator = TDLTranslator(document, {"filename": str(Path(args.tdl).resolve()), "inline": args.inline})
            detailed = translator.translate_detailed(doc, {
                "inline": args.inline,
                "eqnData": args.eqn_data,
                "filename": str(Path(args.tdl).resolve()),
            })
            result = detailed["text"]
            warnings = detailed["warnings"]
            translator_meta = detailed["translator"]
        else:
            target = args.target_format or "json"
            if target == "text":
                parser.error("A --tdl file is required to produce translator text")
            result = equation_to_source(doc, target)

        if args.json_output:
            payload = {"ok": True, "text": result, "warnings": warnings, "translator": translator_meta}
            _write_output(json.dumps(payload, ensure_ascii=False, indent=2), args.output)
        else:
            _write_output(result, args.output)
            if not args.quiet:
                for warning in warnings:
                    sys.stderr.write(f"warning: {warning.get('message', '')}\n")
        return 0
    except (TDLParseError, TDLError, TDLUnsupportedError, ValueError, OSError, json.JSONDecodeError) as exc:
        if args.json_output:
            _write_output(json.dumps({"ok": False, "error": str(exc), "code": getattr(exc, "code", None)}, ensure_ascii=False, indent=2), args.output)
        else:
            sys.stderr.write(f"error: {exc}\n")
        if isinstance(exc, (TDLParseError, TDLError, TDLUnsupportedError)):
            return 3
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
