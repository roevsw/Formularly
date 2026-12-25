"""Command line interface for eqrender.

Examples:
    python -m eqrender render equation.xml -o equation.png --dpi 600
    python -m eqrender render equation.omml -o equation.svg --font-size 12
    python -m eqrender alt equation.xml
    python -m eqrender embed-docx base.docx equation.omml -o out.docx --mode native_fallback
    python -m eqrender embed-pptx base.pptx equation.omml -o out.pptx --mode native_fallback
    python -m eqrender check out.docx out.pptx
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .alttext import alt_text
from .embed import DocxEquationEmbedder, PptxEquationEmbedder
from .package_check import check_package
from .render import render_mathml, render_omml


def _is_omml(src: str) -> bool:
    return ("oMath" in src and ("officeDocument/2006/math" in src or "m:oMath" in src or "oMathPara" in src))


def _load(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _render(src: str, args):
    if _is_omml(src):
        return render_omml(src, font_size_pt=args.font_size, dpi=args.dpi,
                           display=(True if args.display else (False if args.inline else None)),
                           color=args.color, padding_em=args.padding, make_png=True)
    return render_mathml(src, font_size_pt=args.font_size, dpi=args.dpi,
                         display=(True if args.display else (False if args.inline else None)),
                         color=args.color, padding_em=args.padding, make_png=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="eqrender", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("render", help="render OMML or MathML to SVG/PNG")
    p.add_argument("input")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--format", choices=("auto", "svg", "png", "both"), default="auto")
    p.add_argument("--font-size", type=float, default=12.0)
    p.add_argument("--dpi", type=int, default=600)
    p.add_argument("--color", default="#000000")
    p.add_argument("--padding", type=float, default=0.0, help="transparent padding in em")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--display", action="store_true")
    g.add_argument("--inline", action="store_true")

    p = sub.add_parser("alt", help="print accessible text for OMML/MathML")
    p.add_argument("input")
    p.add_argument("--style", choices=("spoken", "linear"), default="spoken")

    p = sub.add_parser("embed-docx", help="insert an equation into a .docx")
    p.add_argument("base")
    p.add_argument("omml")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--mode", choices=("native", "native_fallback", "picture"), default="native_fallback")
    p.add_argument("--inline", action="store_true")
    p.add_argument("--name", default="Equation")
    p.add_argument("--alt", default=None)
    p.add_argument("--part", default=None, help="story part, e.g. word/header1.xml")
    p.add_argument("--font-size", type=float, default=12.0)
    p.add_argument("--dpi", type=int, default=600)

    p = sub.add_parser("embed-pptx", help="insert an equation shape into a .pptx")
    p.add_argument("base")
    p.add_argument("omml")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--mode", choices=("native", "native_fallback", "picture"), default="native_fallback")
    p.add_argument("--inline", action="store_true")
    p.add_argument("--name", default="Equation")
    p.add_argument("--alt", default=None)
    p.add_argument("--x-in", type=float, default=1.0)
    p.add_argument("--y-in", type=float, default=1.0)
    p.add_argument("--font-size", type=float, default=12.0)
    p.add_argument("--dpi", type=int, default=600)

    p = sub.add_parser("check", help="structural check of equation-bearing packages")
    p.add_argument("packages", nargs="+")
    p.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "render":
        src = _load(args.input)
        res = _render(src, args)
        out = Path(args.output)
        fmt = args.format
        if fmt == "auto":
            fmt = "png" if out.suffix.lower() == ".png" else ("both" if out.suffix == "" else "svg")
        wrote = []
        if fmt in ("svg", "both"):
            sp = out if fmt == "svg" else out.with_suffix(".svg")
            sp.write_bytes(res.svg)
            wrote.append(str(sp))
        if fmt in ("png", "both"):
            pp = out if fmt == "png" else out.with_suffix(".png")
            pp.write_bytes(res.png)
            wrote.append(str(pp))
        print(json.dumps({"wrote": wrote, "width_pt": round(res.width_pt, 3),
                          "height_pt": round(res.height_pt, 3), "depth_pt": round(res.depth_pt, 3),
                          "width_emu": res.width_emu, "height_emu": res.height_emu,
                          "baseline_shift_halfpoints": res.baseline_shift_halfpoints,
                          "dpi": res.dpi, "alt": res.alt, "title": res.title}, indent=2))
        return 0
    if args.cmd == "alt":
        print(alt_text(_load(args.input), style=args.style))
        return 0
    if args.cmd == "embed-docx":
        src = _load(args.omml)
        eq = DocxEquationEmbedder(args.base, part=args.part)
        display = not args.inline
        r = eq.add_equation_paragraph(src, display=display, mode=args.mode, name=args.name,
                                      alt=args.alt, font_size_pt=args.font_size, dpi=args.dpi)
        out = eq.save(args.output)
        print(json.dumps({"output": str(out), "docpr_id": r.docpr_id, "rids": r.rids,
                          "media": r.media_parts, "width_emu": r.width_emu,
                          "height_emu": r.height_emu,
                          "position_halfpoints": r.position_halfpoints}, indent=2))
        return 0
    if args.cmd == "embed-pptx":
        from pptx.util import Inches
        src = _load(args.omml)
        eq = PptxEquationEmbedder(args.base)
        r = eq.add_equation_shape(src, x_emu=Inches(args.x_in), y_emu=Inches(args.y_in),
                                  display=not args.inline, mode=args.mode, name=args.name,
                                  alt=args.alt, font_size_pt=args.font_size, dpi=args.dpi)
        out = eq.save(args.output)
        print(json.dumps({"output": str(out), "shape_id": r.shape_id, "rids": r.rids,
                          "media": r.media_parts, "width_emu": r.width_emu,
                          "height_emu": r.height_emu}, indent=2))
        return 0
    if args.cmd == "check":
        ok = True
        reports = []
        for pkg in args.packages:
            rep = check_package(pkg)
            reports.append(rep.to_dict())
            ok = ok and rep.ok
        if args.json:
            print(json.dumps(reports, indent=2))
        else:
            for rep in reports:
                print(f"{rep['path']}: {'OK' if rep['ok'] else 'FAIL'}  {rep['stats']}")
                for e in rep["errors"]:
                    print("  ERROR:", e)
                for w in rep["warnings"]:
                    print("  WARN: ", w)
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
