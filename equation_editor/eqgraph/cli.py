"""Command-line interface for eqgraph."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .errors import EqGraphError
from .mcp import GRAPH_EQUATION_TOOL, SERVER_NAME, SERVER_VERSION, serve_http, serve_stdio
from .render import graph_equation, parse_options


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="eqgraph",
        description="Offline equation graphing and numeric analysis (zero dependencies).",
    )
    p.add_argument("--version", action="version", version=f"{SERVER_NAME} {SERVER_VERSION}")
    sub = p.add_subparsers(dest="command")

    plot = sub.add_parser("plot", help="Render an equation to SVG and/or PNG")
    plot.add_argument("equation", help="Equation string, e.g. 'x^2 - 4' or 'x^2+y^2=25'")
    plot.add_argument("--format", choices=["svg", "png", "both"], default="svg")
    plot.add_argument("--out", default=None, help="Output path prefix (writes PREFIX.svg / PREFIX.png)")
    plot.add_argument("--eq-type", dest="equation_type", default="auto",
                      choices=["auto", "explicit", "implicit", "parametric", "polar"])
    plot.add_argument("--variable", default="x")
    plot.add_argument("--xmin", type=float, default=None)
    plot.add_argument("--xmax", type=float, default=None)
    plot.add_argument("--ymin", type=float, default=None)
    plot.add_argument("--ymax", type=float, default=None)
    plot.add_argument("--tmin", type=float, default=None)
    plot.add_argument("--tmax", type=float, default=None)
    plot.add_argument("--width", type=int, default=640)
    plot.add_argument("--height", type=int, default=480)
    plot.add_argument("--title", default=None)
    plot.add_argument("--x-label", dest="x_label", default="x")
    plot.add_argument("--y-label", dest="y_label", default="y")
    plot.add_argument("--theme", choices=["light", "dark"], default="light")
    plot.add_argument("--features", dest="show_features", action="store_true",
                      help="Overlay roots, extrema, intersections and asymptotes")
    plot.add_argument("--no-grid", dest="show_grid", action="store_false")
    plot.add_argument("--no-minor-grid", dest="show_minor_grid", action="store_false")
    plot.add_argument("--legend", dest="show_legend", action="store_true", default=None)
    plot.add_argument("--no-legend", dest="show_legend", action="store_false")
    plot.add_argument("--samples", type=int, default=None)
    plot.add_argument("--implicit-resolution", type=int, default=161)
    plot.add_argument("--equal-aspect", dest="equal_aspect", action="store_true", default=None)
    plot.add_argument("--no-equal-aspect", dest="equal_aspect", action="store_false")
    plot.add_argument("--include-samples", action="store_true")
    plot.add_argument("--no-analysis", dest="analyze", action="store_false")
    plot.add_argument("--json", action="store_true", help="Print metadata JSON to stdout")
    plot.add_argument("--quiet", action="store_true", help="Suppress the summary line")

    analyze = sub.add_parser("analyze", help="Print numeric analysis and metadata as JSON")
    analyze.add_argument("equation")
    analyze.add_argument("--xmin", dest="x_min", type=float, default=None)
    analyze.add_argument("--xmax", dest="x_max", type=float, default=None)
    analyze.add_argument("--ymin", dest="y_min", type=float, default=None)
    analyze.add_argument("--ymax", dest="y_max", type=float, default=None)
    analyze.add_argument("--samples", type=int, default=None)

    sub.add_parser("mcp", help="Run the MCP JSON-RPC stdio server")
    http = sub.add_parser("http", help="Run the MCP JSON-RPC HTTP server (POST /mcp)")
    http.add_argument("--host", default="127.0.0.1")
    http.add_argument("--port", type=int, default=8765)
    sub.add_parser("schema", help="Print the graph_equation MCP tool definition as JSON")
    return p


def _plot_args_to_options(args: argparse.Namespace) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "equation": args.equation,
        "equation_type": args.equation_type,
        "variable": args.variable,
        "width": args.width,
        "height": args.height,
        "format": args.format,
        "theme": args.theme,
        "show_features": args.show_features,
        "show_grid": args.show_grid,
        "show_minor_grid": args.show_minor_grid,
        "samples": args.samples,
        "implicit_resolution": args.implicit_resolution,
        "include_samples": args.include_samples,
        "analyze": args.analyze,
    }
    for key, val in (
        ("x_min", args.xmin), ("x_max", args.xmax),
        ("y_min", args.ymin), ("y_max", args.ymax),
        ("t_min", args.tmin), ("t_max", args.tmax),
        ("title", args.title), ("x_label", args.x_label), ("y_label", args.y_label),
        ("show_legend", args.show_legend), ("equal_aspect", args.equal_aspect),
    ):
        if val is not None:
            raw[key] = val
    return raw


def run_plot(args: argparse.Namespace) -> int:
    options = parse_options(_plot_args_to_options(args))
    result = graph_equation(options)
    written: list[str] = []
    prefix = args.out
    if prefix:
        base = Path(prefix)
        base.parent.mkdir(parents=True, exist_ok=True)
        if result.svg is not None:
            path = base if base.suffix.lower() == ".svg" else Path(str(base) + ".svg")
            path.write_text(result.svg, encoding="utf-8")
            written.append(str(path))
        if result.png is not None:
            path = base if base.suffix.lower() == ".png" else Path(str(base) + ".png")
            path.write_bytes(result.png)
            written.append(str(path))
    summary = {
        "ok": True,
        "viewport": result.metadata["viewport"],
        "series": [
            {
                "equation": s["equation"], "kind": s["kind"],
                "segments": s["segments"], "points_drawn": s["points_drawn"],
                "analysis": s["analysis"],
            }
            for s in result.metadata["series"]
        ],
        "intersections": result.metadata["intersections"],
        "warnings": result.warnings,
        "written": written,
        "artifacts": {
            "svg_chars": None if result.svg is None else len(result.svg),
            "png_bytes": None if result.png is None else len(result.png),
        },
    }
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    elif not args.quiet:
        vp = result.viewport
        print(
            f"rendered {', '.join(s['equation'] for s in result.metadata['series'])} "
            f"on x=[{vp.xmin:.3g}, {vp.xmax:.3g}], y=[{vp.ymin:.3g}, {vp.ymax:.3g}]"
        )
        for s in result.metadata["series"]:
            an = s["analysis"] or {}
            extra = []
            if an.get("roots"):
                extra.append("roots=" + ", ".join(f"{r:.4g}" for r in an["roots"]))
            if an.get("extrema"):
                extra.append("extrema=" + ", ".join(
                    f"{e['kind'][0]}@({e['x']:.4g},{e['y']:.4g})" for e in an["extrema"]))
            if an.get("integral") is not None:
                extra.append(f"integral={an['integral']:.6g}")
            print(f"  {s['equation']}: {s['points_drawn']} pts" + (
                " | " + "; ".join(extra) if extra else ""))
        if written:
            print("wrote: " + ", ".join(written))
        for w in result.warnings:
            print("warning: " + w, file=sys.stderr)
    return 0


def run_analyze(args: argparse.Namespace) -> int:
    raw: dict[str, Any] = {"equation": args.equation, "format": "svg"}
    for key in ("x_min", "x_max", "y_min", "y_max", "samples"):
        val = getattr(args, key)
        if val is not None:
            raw[key] = val
    options = parse_options(raw)
    result = graph_equation(options)
    print(json.dumps(result.metadata, indent=2, sort_keys=True, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        if args.command == "plot":
            return run_plot(args)
        if args.command == "analyze":
            return run_analyze(args)
        if args.command == "schema":
            print(json.dumps(GRAPH_EQUATION_TOOL, indent=2, sort_keys=False))
            return 0
        if args.command == "mcp":
            return serve_stdio()
        if args.command == "http":
            return serve_http(args.host, args.port)
    except EqGraphError as exc:
        print(f"error [{exc.code}]: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # pragma: no cover
        return 0
    except KeyboardInterrupt:  # pragma: no cover
        return 130
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
