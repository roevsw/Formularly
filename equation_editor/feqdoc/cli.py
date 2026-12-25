"""Command line interface: ``python -m feqdoc <command> ...``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import services
from .numbering import NumberingConfig


def _emit(payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    sys.stdout.write(text + "\n")


def _config(args: argparse.Namespace) -> NumberingConfig:
    return NumberingConfig(
        seq_name=args.seq,
        template=args.template,
        chapter_style=args.chapter_style,
        chapter_sep=args.sep,
        restart_per_chapter=not args.no_restart,
        bookmark_prefix=args.bookmark_prefix,
        number_all_display=args.all_display,
        ref_value=args.ref_value,
    )


def cmd_inspect(args: argparse.Namespace) -> int:
    _emit(services.inspect(args.file))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    report = services.validate(args.file)
    _emit(report)
    return 0 if report["ok"] else 1


def cmd_renumber(args: argparse.Namespace) -> int:
    from .ooxml import Package, detect_host
    from . import numbering

    pkg = Package(args.file)
    host = detect_host(pkg)
    cfg = _config(args)
    if host == "docx":
        report = numbering.renumber_docx(pkg, cfg)
    else:
        report = numbering.renumber_pptx(pkg, cfg)
    data = pkg.save(args.out)
    report["bytes"] = len(data)
    _emit(report)
    return 0


def cmd_format(args: argparse.Namespace) -> int:
    report = services.format_all(
        args.file, out=args.out, size_pt=args.size, color=args.color,
        font=args.font, bold=True if args.bold else (False if args.no_bold else None),
        italic=True if args.italic else (False if args.no_italic else None),
        regenerate=args.regenerate, dpi=args.dpi, ids=args.id or None)
    _emit(report)
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    report = services.convert_legacy(
        args.file, out=args.out, anchor=args.anchor, dpi=args.dpi,
        ids=args.id or None, compat_mode=None if args.no_compat else 15)
    _emit(report)
    return 0


def cmd_to_word(args: argparse.Namespace) -> int:
    report = services.convert_to_word_equations(args.file, out=args.out,
                                                ids=args.id or None)
    _emit(report)
    return 0


def cmd_fallbacks(args: argparse.Namespace) -> int:
    report = services.regenerate_fallbacks(args.file, out=args.out,
                                           dpi=args.dpi, ids=args.id or None)
    _emit(report)
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    report = services.reconcile(args.file, out=args.out, fix=not args.no_fix,
                                prune_orphans=args.prune_orphans, dpi=args.dpi)
    _emit(report)
    return 0


def cmd_xref(args: argparse.Namespace) -> int:
    from .ooxml import Package, detect_host, iter_visible, word_story_parts, w
    from . import numbering
    from .codec import scan_docx
    from .store import EquationStore

    pkg = Package(args.file)
    host = detect_host(pkg)
    store_part = EquationStore.find(pkg)
    store = EquationStore(pkg, store_part) if store_part else None
    if host == "docx":
        objs = scan_docx(pkg, store=store)
        target = next((o for o in objs if o.id == args.eq_id and not o.legacy), None)
        if target is None:
            _emit({"inserted": False, "reason": "equation_not_found", "id": args.eq_id})
            return 1
        part = args.part or target.part
        root = pkg.root(part)
        paras = [el for el in iter_visible(root) if isinstance(el.tag, str) and el.tag == w("p")]
        if args.paragraph is None:
            _emit({"inserted": False, "reason": "paragraph_index_required"})
            return 2
        if not (0 <= args.paragraph < len(paras)):
            _emit({"inserted": False, "reason": "paragraph_index_out_of_range",
                   "paragraphs": len(paras)})
            return 2
        report = numbering.add_cross_reference(
            pkg, part, paras[args.paragraph], args.eq_id,
            prefix=args.prefix, suffix=args.suffix, hyperlink=not args.no_hyperlink,
            store=store)
    else:
        from .ooxml import pptx_slide_parts, p as p_
        from .codec import scan_pptx
        objs = scan_pptx(pkg, store=store)
        target = next((o for o in objs if o.id == args.eq_id and not o.legacy), None)
        if target is None:
            _emit({"inserted": False, "reason": "equation_not_found", "id": args.eq_id})
            return 1
        part = args.part or target.part
        if args.paragraph is None:
            _emit({"inserted": False, "reason": "text_paragraph_index_required"})
            return 2
        root = pkg.root(part)
        paras = list(root.iter())
        # pick every a:p in the slide in document order
        from .contract import A as A_NS
        ap = [el for el in root.iter() if isinstance(el.tag, str) and el.tag == f"{{{A_NS}}}p"]
        if not (0 <= args.paragraph < len(ap)):
            _emit({"inserted": False, "reason": "paragraph_index_out_of_range",
                   "paragraphs": len(ap)})
            return 2
        report = numbering.add_pptx_cross_reference(
            pkg, part, ap[args.paragraph], args.eq_id, prefix=args.prefix,
            suffix=args.suffix, store=store)
    data = pkg.save(args.out)
    report["bytes"] = len(data)
    _emit(report)
    return 0 if report.get("inserted") else 1


def cmd_batch(args: argparse.Namespace) -> int:
    from .ooxml import Package, detect_host
    from . import numbering

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: Dict[str, Any] = {}
    operations = [s.strip() for s in args.ops.split(",") if s.strip()]
    for file in args.files:
        src = Path(file)
        pkg = Package(str(src))
        host = detect_host(pkg)
        report: Dict[str, Any] = {"operations": []}
        for op_spec in operations:
            name, _, params = op_spec.partition(":")
            opts: Dict[str, str] = {}
            for kv in params.split(";"):
                if "=" in kv:
                    k, _, v = kv.partition("=")
                    opts[k.strip()] = v.strip()
            if name == "convert":
                r = services.convert_legacy(pkg, anchor=opts.get("anchor", "drawing"))
                report["operations"].append({"op": "convert", **r})
            elif name == "renumber":
                cfg = NumberingConfig()
                if "template" in opts:
                    cfg.template = opts["template"]
                if "seq" in opts:
                    cfg.seq_name = opts["seq"]
                if "chapter_style" in opts:
                    cfg.chapter_style = opts["chapter_style"]
                cfg.number_all_display = opts.get("all_display", "0") in ("1", "true", "yes")
                r = (numbering.renumber_docx(pkg, cfg) if host == "docx"
                     else numbering.renumber_pptx(pkg, cfg))
                report["operations"].append({"op": "renumber", **r})
            elif name == "format":
                r = services.format_all(
                    pkg,
                    size_pt=float(opts["size"]) if "size" in opts else None,
                    color=opts.get("color"),
                    font=opts.get("font"),
                    bold=True if opts.get("bold") == "1" else None,
                    italic=True if opts.get("italic") == "1" else None,
                    regenerate=opts.get("regenerate", "0") in ("1", "true", "yes"))
                report["operations"].append({"op": "format", **{k: v for k, v in r.items() if k != "bytes"}})
            elif name == "fallbacks":
                r = services.regenerate_fallbacks(pkg)
                report["operations"].append({"op": "fallbacks", **{k: v for k, v in r.items() if k != "bytes"}})
            elif name == "reconcile":
                r = services.reconcile(pkg, prune_orphans=opts.get("prune", "0") in ("1", "true", "yes"))
                report["operations"].append({"op": "reconcile", **{k: v for k, v in r.items() if k != "bytes"}})
            else:
                report["operations"].append({"op": name, "error": "unknown operation"})
        dst = out_dir / (src.stem + ".out" + src.suffix)
        pkg.save(str(dst))
        report["output"] = str(dst)
        results[str(src)] = report
    _emit(results)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="feqdoc",
                                description="Document services for Formularly equation objects")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("inspect", help="list equation objects in a package")
    s.add_argument("file")
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("validate", help="check package and object invariants")
    s.add_argument("file")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("renumber", help="renumber display equations and REF fields")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--template", default="({n})")
    s.add_argument("--seq", default="Equation")
    s.add_argument("--chapter-style", default=None)
    s.add_argument("--sep", default="-")
    s.add_argument("--no-restart", action="store_true")
    s.add_argument("--bookmark-prefix", default="feqnum_")
    s.add_argument("--all-display", action="store_true")
    s.add_argument("--ref-value", choices=["number", "display"], default="number")
    s.set_defaults(func=cmd_renumber)

    s = sub.add_parser("format", help="apply formatting and rebuild pictures")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--size", type=float)
    s.add_argument("--color")
    s.add_argument("--font")
    s.add_argument("--bold", action="store_true")
    s.add_argument("--no-bold", action="store_true")
    s.add_argument("--italic", action="store_true")
    s.add_argument("--no-italic", action="store_true")
    s.add_argument("--regenerate", action="store_true")
    s.add_argument("--dpi", type=int, default=600)
    s.add_argument("--id", action="append")
    s.set_defaults(func=cmd_format)

    s = sub.add_parser("convert", help="convert legacy OMML equations to own objects")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--anchor", choices=["drawing", "object"], default="drawing")
    s.add_argument("--dpi", type=int, default=600)
    s.add_argument("--id", action="append")
    s.add_argument("--no-compat", action="store_true")
    s.set_defaults(func=cmd_convert)

    s = sub.add_parser("to-word-equations", help="convert own objects back to native equations")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--id", action="append")
    s.set_defaults(func=cmd_to_word)

    s = sub.add_parser("fallbacks", help="regenerate picture fallbacks from stored payloads")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--dpi", type=int, default=600)
    s.add_argument("--id", action="append")
    s.set_defaults(func=cmd_fallbacks)

    s = sub.add_parser("reconcile", help="repair duplicate ids, stale copies and orphans")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--dpi", type=int, default=600)
    s.add_argument("--no-fix", action="store_true")
    s.add_argument("--prune-orphans", action="store_true")
    s.set_defaults(func=cmd_reconcile)

    s = sub.add_parser("xref", help="insert a cross-reference to a numbered equation")
    s.add_argument("file")
    s.add_argument("--out")
    s.add_argument("--eq-id", required=True)
    s.add_argument("--part")
    s.add_argument("--paragraph", type=int, required=True)
    s.add_argument("--prefix", default="Eq. (")
    s.add_argument("--suffix", default=")")
    s.add_argument("--no-hyperlink", action="store_true")
    s.set_defaults(func=cmd_xref)

    s = sub.add_parser("batch", help="run operations over several documents")
    s.add_argument("files", nargs="+")
    s.add_argument("--ops", default="convert,renumber")
    s.add_argument("--out-dir", default="out")
    s.set_defaults(func=cmd_batch)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
