"""Command line access to the Formularly accessibility and MathML helpers.

Examples::

    python -m eqaccess mathml examples/quadratic-formula.eqe
    python -m eqaccess speak examples/quadratic-formula.eqe --style linear
    python -m eqaccess parse-mathml formula.mathml -o formula.json
    python -m eqaccess attrs examples/quadratic-formula.eqe --index 2
    python -m eqaccess audit document.docx slide.pptx --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional, Sequence

from . import __version__, a11y, ast as A, audit, mathml as M, speech as S


def _read_text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8-sig")


def load_ast(path: str) -> Any:
    """Load an AST root or an ``.eqe`` document (``{"ast": ...}``)."""
    text = _read_text(path)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{path}: not a JSON equation document ({exc})") from exc
    if isinstance(data, dict) and isinstance(data.get("ast"), dict):
        data = data["ast"]
    return A.normalize_math(data)


def _write_output(text: str, out: Optional[str]) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")


def _cmd_mathml(args: argparse.Namespace) -> int:
    doc = load_ast(args.input)
    alttext = None
    if args.alttext:
        alttext = a11y.accessible_name(doc, style="spoken", max_len=None)
    text = M.to_mathml_document(doc, mode=args.mode, semantics=not args.no_semantics,
                                alttext=alttext)
    _write_output(text, args.output)
    return 0


def _cmd_parse_mathml(args: argparse.Namespace) -> int:
    source = _read_text(args.input)
    doc = M.parse_mathml(source, style="inline" if args.inline else None)
    payload = json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2)
    _write_output(payload + "\n", args.output)
    return 0


def _cmd_speak(args: argparse.Namespace) -> int:
    text_input = _read_text(args.input)
    is_latex = args.latex or (args.input != "-" and args.input.lower().endswith(".tex"))
    if is_latex:
        if args.style == "linear":
            spoken = S.collapse(text_input)
        else:
            spoken = S.latex_to_speech(text_input)
    else:
        try:
            data = json.loads(text_input)
        except ValueError:
            spoken = S.speak_math(text_input)
        else:
            doc = data["ast"] if isinstance(data, dict) and isinstance(data.get("ast"), dict) else data
            if args.style == "linear":
                spoken = S.linear_text(doc)
            else:
                spoken = S.ast_to_speech(doc)
    if args.max_len:
        spoken = a11y.accessible_name(spoken, style="spoken", max_len=args.max_len) \
            if args.style != "linear" else S.alt_text(spoken, style="linear", max_len=args.max_len)
    if not args.no_period and args.style != "linear" and spoken and spoken[-1] not in ".?!":
        spoken += "."
    _write_output(spoken, args.output)
    return 0


def _cmd_attrs(args: argparse.Namespace) -> int:
    doc = load_ast(args.input)
    ooxml = a11y.ooxml_picture_attrs(doc, index=args.index, equation_id=args.equation_id)
    svg_attrs = a11y.svg_a11y_attrs(doc)
    payload = {
        "ooxml": ooxml,
        "svg": svg_attrs,
        "svg_markup": a11y.svg_a11y_markup(doc),
        "html": a11y.html_attrs(doc),
    }
    _write_output(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n", args.output)
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    reports = []
    for target in args.paths:
        p = Path(target)
        if p.suffix.lower() in (".docx", ".pptx", ".docm", ".pptm"):
            report = audit.audit_ooxml(p, all_pictures=args.all_pictures)
        elif p.suffix.lower() == ".svg":
            report = audit.audit_svg(p.read_text(encoding="utf-8-sig"),
                                     require_description=not args.no_require_description)
        elif p.suffix.lower() in (".html", ".htm"):
            report = audit.audit_html(p.read_text(encoding="utf-8-sig"),
                                      require_alttext=not args.no_require_alttext)
        elif p.suffix.lower() in (".json", ".eqe"):
            report = audit.audit_file(p)
        else:
            report = audit.audit_mathml(p.read_text(encoding="utf-8-sig"),
                                        require_alttext=not args.no_require_alttext)
        reports.append(report)
    if args.json:
        payload = [r.to_dict() for r in reports]
        _write_output(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n", None)
    else:
        for report in reports:
            sys.stdout.write(report.format_text() + "\n")
    return 0 if all(r.ok for r in reports) else 1


def _cmd_version(_: argparse.Namespace) -> int:
    sys.stdout.write(f"eqaccess {__version__}\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eqaccess", description=__doc__)
    parser.set_defaults(func=None)
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("mathml", help="serialise an equation AST to presentation MathML")
    p.add_argument("input", help="AST JSON or .eqe file, or - for stdin")
    p.add_argument("-o", "--output")
    p.add_argument("--mode", choices=("core", "full"), default="core")
    p.add_argument("--no-semantics", action="store_true", help="omit the lossless AST annotation")
    p.add_argument("--alttext", action="store_true", help="include the spoken alttext attribute")
    p.set_defaults(func=_cmd_mathml)

    p = sub.add_parser("parse-mathml", help="parse MathML into a Formularly AST")
    p.add_argument("input", help="MathML file, or - for stdin")
    p.add_argument("-o", "--output")
    p.add_argument("--inline", action="store_true", help="force the inline display style")
    p.set_defaults(func=_cmd_parse_mathml)

    p = sub.add_parser("speak", help="spoken or linear description of an equation")
    p.add_argument("input", help="AST JSON/.eqe, .tex file, or - for stdin")
    p.add_argument("-o", "--output")
    p.add_argument("--style", choices=("spoken", "linear"), default="spoken")
    p.add_argument("--latex", action="store_true", help="treat the input as LaTeX source")
    p.add_argument("--max-len", type=int, default=None)
    p.add_argument("--no-period", action="store_true")
    p.set_defaults(func=_cmd_speak)

    p = sub.add_parser("attrs", help="picture alt-text and ARIA attributes for an equation")
    p.add_argument("input", help="AST JSON or .eqe file, or - for stdin")
    p.add_argument("-o", "--output")
    p.add_argument("--index", type=int, default=None, help="equation number used to make the name unique")
    p.add_argument("--id", dest="equation_id", default=None, help="equation identifier used in the name")
    p.set_defaults(func=_cmd_attrs)

    p = sub.add_parser("audit", help="check accessibility of equations in files")
    p.add_argument("paths", nargs="+", help=".docx, .pptx, .svg, .html, MathML or .eqe files")
    p.add_argument("--json", action="store_true")
    p.add_argument("--all-pictures", action="store_true", help="require alt text on every picture, not only equations")
    p.add_argument("--no-require-alttext", dest="no_require_alttext", action="store_true")
    p.add_argument("--no-require-description", dest="no_require_description", action="store_true")
    p.set_defaults(func=_cmd_audit)

    p = sub.add_parser("version", help="print the module version")
    p.set_defaults(func=_cmd_version)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args))
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"eqaccess: {exc}\n")
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
