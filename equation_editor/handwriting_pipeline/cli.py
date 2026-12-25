"""Command-line interface for the handwriting/OCR input pipeline."""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from typing import Any, Dict, List, Optional

from . import __version__
from .errors import PipelineError
from .mcp_server import TOOL_DEFINITIONS, make_http_server, serve_stdio
from .pipeline import convert, list_providers, normalize_latex_tool
from .strokefont import text_to_strokes

IMAGE_EXTS = {".png", ".pnm", ".pgm", ".ppm", ".pbm", ".bmp", ".jpg", ".jpeg",
              ".gif", ".webp"}
SVG_EXTS = {".svg"}


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="handwriting-pipeline",
        description="Offline-first handwriting/OCR input pipeline and MCP server.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="run the MCP JSON-RPC server")
    p_serve.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    p_serve.add_argument("--http", action="store_true", help="alias for --transport http")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--verbose", action="store_true")

    p_tools = sub.add_parser("tools", help="print MCP tool definitions / JSON schemas")
    p_tools.add_argument("--name", help="print only one tool definition")

    p_providers = sub.add_parser("providers", help="list providers and capabilities")
    p_providers.add_argument("--json", action="store_true", default=True)

    p_rec = sub.add_parser("recognize", help="recognize a strokes/image/svg/text file")
    p_rec.add_argument("--input", "-i", required=True,
                       help="input file path, or '-' for stdin")
    p_rec.add_argument("--input-type", default="auto",
                       choices=["auto", "strokes", "image", "svg", "text", "latex"])
    p_rec.add_argument("--mime-type")
    p_rec.add_argument("--domain", choices=["math", "chemistry"], default="math")
    p_rec.add_argument("--provider")
    p_rec.add_argument("--max-alternatives", type=int, default=3)
    p_rec.add_argument("--min-confidence", type=float, default=0.0)
    p_rec.add_argument("--no-fallback", action="store_true")
    p_rec.add_argument("--no-ast", action="store_true")
    p_rec.add_argument("--compact", action="store_true", help="single-line JSON output")

    p_norm = sub.add_parser("normalize", help="normalise/validate LaTeX or Unicode math")
    p_norm.add_argument("latex", nargs="?", help="LaTeX text; reads stdin if omitted")
    p_norm.add_argument("--no-repair", action="store_true")
    p_norm.add_argument("--fix-ocr-confusions", action="store_true")
    p_norm.add_argument("--no-openmath", action="store_true")

    p_demo = sub.add_parser("demo-strokes", help="emit stroke-font JSON for a text string")
    p_demo.add_argument("text")
    p_demo.add_argument("--size", type=float, default=120.0)
    p_demo.add_argument("--jitter", type=float, default=0.0)
    p_demo.add_argument("--seed", type=int, default=0)

    sub.add_parser("selftest", help="run built-in offline smoke checks")
    return parser


def _read_input(path: str) -> bytes:
    if path == "-":
        return sys.stdin.buffer.read()
    with open(path, "rb") as fh:
        return fh.read()


def _cmd_serve(args: argparse.Namespace) -> int:
    if args.http or args.transport == "http":
        srv = make_http_server(args.host, args.port, verbose=args.verbose)
        print(f"handwriting-pipeline MCP HTTP server listening on http://{args.host}:{args.port}/mcp",
              file=sys.stderr, flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0
    serve_stdio()
    return 0


def _cmd_tools(args: argparse.Namespace) -> int:
    tools = TOOL_DEFINITIONS
    if args.name:
        tools = [t for t in tools if t["name"] == args.name]
        if not tools:
            print(json.dumps({"error": f"unknown tool {args.name!r}"}), file=sys.stderr)
            return 1
        _print_json(tools[0])
        return 0
    _print_json({"tools": tools})
    return 0


def _cmd_providers(args: argparse.Namespace) -> int:
    _print_json(list_providers())
    return 0


def _cmd_recognize(args: argparse.Namespace) -> int:
    data = _read_input(args.input)
    input_type = args.input_type
    args_dict: Dict[str, Any] = {
        "domain": args.domain,
        "max_alternatives": args.max_alternatives,
        "min_confidence": args.min_confidence,
        "allow_fallback": not args.no_fallback,
        "return_ast": not args.no_ast,
    }
    if args.provider:
        args_dict["provider"] = args.provider
    ext = os.path.splitext(args.input)[1].lower() if args.input != "-" else ""
    if input_type == "auto":
        if ext in IMAGE_EXTS:
            input_type = "image"
        elif ext in SVG_EXTS:
            input_type = "svg"
        elif ext == ".json":
            input_type = "strokes"
        elif args.input == "-":
            try:
                text = data.decode("utf-8")
                stripped = text.lstrip()
                if stripped.startswith("<") and "<svg" in stripped[:2000].lower():
                    input_type = "svg"
                elif stripped.startswith("{") or stripped.startswith("["):
                    try:
                        obj = json.loads(text)
                        input_type = "strokes"
                    except json.JSONDecodeError:
                        input_type = "text"
                else:
                    input_type = "text"
            except UnicodeDecodeError:
                input_type = "image"
        else:
            input_type = "text"
    if input_type == "image":
        args_dict["image_base64"] = base64.b64encode(data).decode("ascii")
        args_dict["mime_type"] = args.mime_type
    elif input_type == "strokes":
        try:
            args_dict["strokes"] = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"strokes input is not valid JSON: {exc}") from exc
    elif input_type == "svg":
        args_dict["svg"] = data.decode("utf-8")
    else:
        args_dict[input_type] = data.decode("utf-8")
    result = convert(args_dict)
    out = result.to_dict(include_ast=not args.no_ast)
    if args.compact:
        print(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    else:
        _print_json(out)
    return 0


def _cmd_normalize(args: argparse.Namespace) -> int:
    text = args.latex
    if text is None:
        text = sys.stdin.read()
    out = normalize_latex_tool({
        "latex": text,
        "repair": not args.no_repair,
        "fix_ocr_confusions": args.fix_ocr_confusions,
        "include_openmath": not args.no_openmath,
    })
    _print_json(out)
    return 0


def _cmd_demo_strokes(args: argparse.Namespace) -> int:
    strokes = text_to_strokes(args.text, size=args.size, jitter=args.jitter, seed=args.seed)
    _print_json({"strokes": strokes})
    return 0


def _cmd_selftest() -> int:
    checks = []
    cases = [("x+1=2", "x + 1 = 2"), ("2x+3=7", "2x + 3 = 7"),
             ("12+3", "12 + 3"), ("sin x", r"\sin x")]
    ok = True
    for text, expected in cases:
        try:
            res = convert({"strokes": text_to_strokes(text)})
            got = res.best.latex if res.best else None
            passed = got == expected
        except PipelineError as exc:
            got = f"error: {exc}"
            passed = False
        ok = ok and passed
        checks.append({"input": text, "expected": expected, "got": got, "ok": passed})
    _print_json({"ok": ok, "checks": checks})
    return 0 if ok else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            return _cmd_serve(args)
        if args.command == "tools":
            return _cmd_tools(args)
        if args.command == "providers":
            return _cmd_providers(args)
        if args.command == "recognize":
            return _cmd_recognize(args)
        if args.command == "normalize":
            return _cmd_normalize(args)
        if args.command == "demo-strokes":
            return _cmd_demo_strokes(args)
        if args.command == "selftest":
            return _cmd_selftest()
    except PipelineError as exc:
        _print_json({"ok": False, "error": exc.to_dict()})
        return 1
    except (OSError, ValueError) as exc:
        _print_json({"ok": False, "error": {"code": "cli_error", "message": str(exc)}})
        return 1
    parser.print_help()
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
