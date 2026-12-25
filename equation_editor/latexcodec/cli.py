"""Command-line interface for the latexcodec converters.

Examples::

    python -m latexcodec.cli latex2ast "\\frac{a+b}{c}"
    python -m latexcodec.cli latex2latex "x^2+2x-1=0"
    python -m latexcodec.cli latex2mathml "\\int_0^1 x^2\\,dx"
    python -m latexcodec.cli latex2openmath "\\sin^2 x + \\cos^2 x = 1"
    python -m latexcodec.cli mathml2latex equation.xml
    python -m latexcodec.cli latex2sympy "x^2 + 2x - 1 = 0"
    python -m latexcodec.cli validate "\\frac{1}{2}"
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import ast_nodes as A
from .parser import parse_latex
from .generator import to_latex, to_latex_document
from .mathml import to_mathml, mathml_to_latex, from_mathml
from .openmath import to_openmath_json, to_openmath_xml, from_openmath_json


def _read_input(arg: str) -> str:
    if arg == "-":
        return sys.stdin.read()
    try:
        import os
        if os.path.exists(arg):
            with open(arg, "r", encoding="utf-8") as fh:
                return fh.read()
    except OSError:
        pass
    return arg


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="latexcodec", description="LaTeX/MathML/OpenMath codec CLI")
    parser.add_argument("--version", action="version", version="latexcodec 0.4.1.0")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("latex2ast", "latex2latex", "latex2mathml", "latex2openmath",
                 "latex2openmath-xml", "latex2sympy", "validate", "normalize"):
        p = sub.add_parser(name)
        p.add_argument("input", help="LaTeX string, file path, or '-' for stdin")
        p.add_argument("--display", action="store_true")
        p.add_argument("--pretty", action="store_true")
        p.add_argument("--autosize-delims", action="store_true")
        p.add_argument("--explicit-times", action="store_true")
        p.add_argument("--strict", action="store_true")
        p.add_argument("--sort-terms", action="store_true")

    p_m2l = sub.add_parser("mathml2latex")
    p_m2l.add_argument("input")
    p_m2l.add_argument("--display", action="store_true")

    p_om = sub.add_parser("openmath2latex")
    p_om.add_argument("input")

    args = parser.parse_args(argv)
    raw = _read_input(args.input)

    if args.command == "mathml2latex":
        res = from_mathml(raw)
        print(to_latex(res["ast"], autosize_delims=args.display))
        if res["warnings"]:
            print("warnings:", "; ".join(res["warnings"]), file=sys.stderr)
        return 0
    if args.command == "openmath2latex":
        obj = json.loads(raw)
        ast = from_openmath_json(obj)
        print(to_latex(ast))
        return 0

    res = parse_latex(raw, display=args.display or None, strict=args.strict)
    ast = res["ast"]
    if args.command == "latex2ast":
        print(json.dumps(ast, ensure_ascii=False, indent=2 if args.pretty else None))
    elif args.command == "latex2latex":
        opts = {"autosize_delims": args.autosize_delims, "explicit_times": args.explicit_times}
        print(to_latex_document(ast, display=raw.strip().startswith("$$") or args.display, **opts)
              if raw.strip().startswith("$$") else to_latex(ast, **opts))
    elif args.command == "latex2mathml":
        print(to_mathml(ast, display=args.display))
    elif args.command == "latex2openmath":
        print(json.dumps(to_openmath_json(ast), ensure_ascii=False, indent=2 if args.pretty else None))
    elif args.command == "latex2openmath-xml":
        print(to_openmath_xml(ast))
    elif args.command == "latex2sympy":
        from .sympy_bridge import ast_to_sympy, sympy_available
        if not sympy_available():
            print("SymPy is not installed", file=sys.stderr)
            return 2
        print(ast_to_sympy(ast))
    elif args.command == "validate":
        problems = A.validate(ast)
        report = {"ok": not problems and not res["errors"] and not res["warnings"],
                  "valid": not problems,
                  "node_count": A.count_nodes(ast), "problems": problems,
                  "warnings": res["warnings"], "errors": res["errors"]}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    elif args.command == "normalize":
        canon = A.canonicalize(ast, flatten=True, sort=args.sort_terms)
        print(json.dumps({"ast": canon, "latex": to_latex(ast),
                          "canonical_latex": to_latex(canon), "semantic_hash": A.ast_hash(ast)},
                         ensure_ascii=False, indent=2 if args.pretty else None))
    if res["warnings"] and args.command not in ("validate",):
        print("warnings:", "; ".join(res["warnings"][:10]), file=sys.stderr)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
