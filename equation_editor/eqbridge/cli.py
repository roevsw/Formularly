"""Command line front-end for eqbridge."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import clipboard as C
from . import numbering as num
from .docx import DocxEditor
from .latex_simple import latex_to_omml
from .opc import Package
from .pptx import PptxEditor, slide_parts_in_order
from .render import render_png, render_svg


def _open(path: str):
    pkg = Package(path)
    if pkg.has("word/document.xml"):
        return DocxEditor(pkg), "docx"
    if pkg.has("ppt/presentation.xml"):
        return PptxEditor(pkg), "pptx"
    raise SystemExit(f"{path}: neither a .docx nor a .pptx package")


def cmd_inspect(args):
    ed, kind = _open(args.file)
    data = {"file": args.file, "kind": kind, "equations": ed.summary(),
            "validation": ed.validate(),
            "store_records": len(ed.store)}
    print(json.dumps(data, indent=2, ensure_ascii=False))


def cmd_validate(args):
    ed, kind = _open(args.file)
    res = ed.validate()
    print(json.dumps(res, indent=2))
    if res["errors"]:
        raise SystemExit(1)


def cmd_insert(args):
    ed, kind = _open(args.file)
    latex = args.latex
    if kind == "docx":
        rec = ed.insert_display_equation(latex=latex, numbered=args.numbered,
                                         render_fallback=args.fallback,
                                         fontsize=args.fontsize)
        if args.chapter_style:
            cfg = num.NumberingConfig(chapter_style=args.chapter_style,
                                      template=args.template)
            ed.set_numbering_config(cfg)
            ed.renumber(cfg)
    else:
        slides = slide_parts_in_order(ed.pkg)
        idx = args.slide - 1
        if not (0 <= idx < len(slides)):
            raise SystemExit(f"slide {args.slide} out of range 1..{len(slides)}")
        rec = ed.insert_display_equation(slides[idx], latex=latex,
                                         numbered=args.numbered,
                                         render_fallback=args.fallback,
                                         picture_shape=args.fallback,
                                         fontsize=args.fontsize)
    ed.save(args.output or args.file)
    print(f"inserted {rec.id} -> {args.output or args.file}")


def cmd_renumber(args):
    ed, kind = _open(args.file)
    if kind == "docx":
        cfg = num.NumberingConfig(template=args.template,
                                  chapter_style=args.chapter_style,
                                  chapter_sep=args.chapter_sep)
        if args.chapter_style:
            ed.set_numbering_config(cfg)
        rep = ed.renumber(cfg)
    else:
        rep = ed.renumber_slides(number_template=args.template)
    ed.save(args.output or args.file)
    print(json.dumps(rep, indent=2))


def cmd_format(args):
    ed, kind = _open(args.file)
    rep = ed.format_all(size_pt=args.size, color=args.color, font=args.font,
                        bold=args.bold, italic=args.italic,
                        regenerate_fallback=args.regenerate_fallback)
    ed.save(args.output or args.file)
    print(json.dumps(rep, indent=2))


def cmd_reconcile(args):
    ed, kind = _open(args.file)
    rep = ed.reconcile()
    ed.save(args.output or args.file)
    print(json.dumps(rep, indent=2, ensure_ascii=False))


def cmd_clipboard(args):
    om = latex_to_omml(args.latex, display=args.display)
    png = render_png(args.latex).data if args.png else None
    svg = render_svg(args.latex).data if args.svg else None
    payload = C.build_clipboard_payload(omml=om, latex=args.latex, ast={"latex": args.latex},
                                        png_bytes=png, svg_bytes=svg,
                                        cf_html=args.cf_html)
    os.makedirs(args.outdir, exist_ok=True)
    names = {
        "text/html": "clipboard.html", "text/plain": "clipboard.txt",
        "text/rtf": "clipboard.rtf", "image/png": "clipboard.png",
        "image/svg+xml": "clipboard.svg", "application/mathml+xml": "clipboard.mathml",
        "application/x-omml": "clipboard.omml.xml", "application/x-latex": "clipboard.tex",
        "application/x-eqbridge-json": "clipboard.eqbridge.json",
    }
    for k, v in payload.items():
        fn = os.path.join(args.outdir, names.get(k, k.replace("/", "_")))
        with open(fn, "wb") as fh:
            fh.write(v)
    print(json.dumps({k: len(v) for k, v in payload.items()}, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eqbridge", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("inspect", help="list equations + validation report")
    s.add_argument("file")
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("validate", help="validate package structure")
    s.add_argument("file")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("insert", help="insert a display equation from LaTeX")
    s.add_argument("file")
    s.add_argument("--latex", required=True)
    s.add_argument("--output")
    s.add_argument("--numbered", action="store_true")
    s.add_argument("--fallback", action="store_true", help="render PNG/SVG fallback")
    s.add_argument("--fontsize", type=float, default=12.0)
    s.add_argument("--slide", type=int, default=1)
    s.add_argument("--template", default="({n})")
    s.add_argument("--chapter-style")
    s.set_defaults(func=cmd_insert)

    s = sub.add_parser("renumber", help="renumber equations and refresh REF fields")
    s.add_argument("file")
    s.add_argument("--output")
    s.add_argument("--template", default="({n})")
    s.add_argument("--chapter-style")
    s.add_argument("--chapter-sep", default="-")
    s.set_defaults(func=cmd_renumber)

    s = sub.add_parser("format", help="batch-format all equations")
    s.add_argument("file")
    s.add_argument("--output")
    s.add_argument("--size", type=float)
    s.add_argument("--color")
    s.add_argument("--font")
    s.add_argument("--bold", action="store_true", default=None)
    s.add_argument("--italic", action="store_true", default=None)
    s.add_argument("--regenerate-fallback", action="store_true")
    s.set_defaults(func=cmd_format)

    s = sub.add_parser("reconcile", help="detect external edits and repair anchors")
    s.add_argument("file")
    s.add_argument("--output")
    s.set_defaults(func=cmd_reconcile)

    s = sub.add_parser("clipboard", help="write clipboard payload flavours to a directory")
    s.add_argument("--latex", required=True)
    s.add_argument("--outdir", default="clipboard_out")
    s.add_argument("--display", action="store_true")
    s.add_argument("--png", action="store_true")
    s.add_argument("--svg", action="store_true")
    s.add_argument("--cf-html", action="store_true", default=False,
                   help="wrap text/html in a Windows CF_HTML header")
    s.set_defaults(func=cmd_clipboard)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
