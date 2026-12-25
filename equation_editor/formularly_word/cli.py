"""Command line entry points for the Word automation toolkit."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

from . import __version__
from . import applescript, payload as P, powerpoint_mac, protocol as PR, service as SVC, vba, vsto


def emit_tree(out_dir: Path, *, service_url: str = PR.SERVICE_DEFAULT) -> Dict[str, Path]:
    out = Path(out_dir)
    written: Dict[str, Path] = {}
    for name, path in vba.generate_vba(out / "vba", service_default=service_url).items():
        written[f"vba/{name}"] = path
    for name, path in vsto.generate_vsto(out / "vsto", service_default=service_url).items():
        written[f"vsto/{name}"] = path
    for name, path in applescript.generate_mac(out / "mac", service_default=service_url).items():
        written[f"mac/{name}"] = path
    for name, path in powerpoint_mac.generate_powerpoint_vba(out / "powerpoint-mac", service_default=service_url).items():
        written[f"powerpoint-mac/{name}"] = path
    return written


def _read_generated(root: Path) -> Dict[str, str]:
    files: Dict[str, str] = {}
    for rel in (
        "vba/Formularly.bas", "vba/FormularlyEvents.cls", "vba/FormularlyRibbon.xml",
        "vsto/ThisAddIn.cs", "vsto/ThisAddIn.Designer.cs", "vsto/FormularlyRibbon.cs",
        "vsto/FormularlyObjects.cs", "vsto/FormularlyClient.cs",
        "vsto/Ribbon.xml", "vsto/EquationEditorWordAddIn.csproj",
        "vsto/Properties/AssemblyInfo.cs", "mac/FormularlyWord.applescript",
        "mac/FormularlyPowerPoint.applescript", f"mac/{PR.CLIPBOARD_HELPER}",
        "powerpoint-mac/FormularlyPowerPoint.bas", "powerpoint-mac/FormularlyPowerPointEvents.cls",
        "powerpoint-mac/FormularlyPowerPointRibbon.xml",
    ):
        path = root / rel
        if path.exists():
            files[rel] = path.read_bytes().decode("utf-8")
    return files


def check_tree(root: Path) -> List[str]:
    files = _read_generated(root)
    errors: List[str] = []
    vba_files = {
        "Formularly.bas": files.get("vba/Formularly.bas", ""),
        "FormularlyEvents.cls": files.get("vba/FormularlyEvents.cls", ""),
        "FormularlyRibbon.xml": files.get("vba/FormularlyRibbon.xml", ""),
    }
    errors += [f"vba: {e}" for e in vba.validate_vba_sources(vba_files)]
    vsto_files = {
        "ThisAddIn.cs": files.get("vsto/ThisAddIn.cs", ""),
        "ThisAddIn.Designer.cs": files.get("vsto/ThisAddIn.Designer.cs", ""),
        "FormularlyRibbon.cs": files.get("vsto/FormularlyRibbon.cs", ""),
        "FormularlyObjects.cs": files.get("vsto/FormularlyObjects.cs", ""),
        "FormularlyClient.cs": files.get("vsto/FormularlyClient.cs", ""),
        "Properties/AssemblyInfo.cs": files.get("vsto/Properties/AssemblyInfo.cs", ""),
        "Ribbon.xml": files.get("vsto/Ribbon.xml", ""),
        "EquationEditorWordAddIn.csproj": files.get("vsto/EquationEditorWordAddIn.csproj", ""),
    }
    errors += [f"vsto: {e}" for e in vsto.validate_vsto_sources(vsto_files)]
    errors += [f"mac: {e}" for e in applescript.validate_applescript_source(files.get("mac/FormularlyWord.applescript", ""), target="word")]
    errors += [f"mac: {e}" for e in applescript.validate_applescript_source(files.get("mac/FormularlyPowerPoint.applescript", ""), target="powerpoint")]
    errors += [f"mac: {e}" for e in applescript.validate_clipboard_helper(files.get(f"mac/{PR.CLIPBOARD_HELPER}", ""))]
    powerpoint_files = {
        "FormularlyPowerPoint.bas": files.get("powerpoint-mac/FormularlyPowerPoint.bas", ""),
        "FormularlyPowerPointEvents.cls": files.get("powerpoint-mac/FormularlyPowerPointEvents.cls", ""),
        "FormularlyPowerPointRibbon.xml": files.get("powerpoint-mac/FormularlyPowerPointRibbon.xml", ""),
    }
    errors += [f"powerpoint-mac: {e}" for e in powerpoint_mac.validate_powerpoint_vba_sources(powerpoint_files)]
    return errors


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="formularly_word", description="Formularly equation objects for Word")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    emit = sub.add_parser("emit", help="write the VBA, VSTO and macOS sources")
    emit.add_argument("--out", required=True, help="output folder")
    emit.add_argument("--service", default=PR.SERVICE_DEFAULT, help="local Formularly service address")

    check = sub.add_parser("check", help="check an emitted source tree")
    check.add_argument("--dir", default=str(Path(__file__).resolve().parent.parent / "generated"))

    serve = sub.add_parser("serve", help="run the local automation service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--root", default=None, help="folder for prepared request files")

    sub.add_parser("manifest-example", help="print an example response manifest")

    args = parser.parse_args(argv)
    if args.command == "emit":
        written = emit_tree(Path(args.out), service_url=args.service)
        for rel in sorted(written):
            print(rel)
        return 0
    if args.command == "check":
        errors = check_tree(Path(args.dir))
        if errors:
            for err in errors:
                print("error:", err, file=sys.stderr)
            return 1
        print("sources ok")
        return 0
    if args.command == "serve":
        server = SVC.make_automation_server(args.host, args.port, root=args.root)
        host, port = server.server_address[:2]
        print(f"Formularly Word automation service on http://{host}:{port}")
        print(f"  health: http://{host}:{port}{PR.ENDPOINTS['health']}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    if args.command == "manifest-example":
        sample = P.EquationPayload.new(
            {"version": 1, "type": "math", "style": "display", "children": []},
            latex="x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}",
            display=True,
            metrics=P.Metrics(width_pt=96.3, height_pt=34.6, baseline_pt=12.0),
        )
        print(PR.encode_manifest({
            "ok": True, "action": "insert-display", "id": sample.id, "rev": sample.rev,
            "display": True, "alt_text": P.build_alt_text(sample),
            "width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0,
            "position_half_points": 0,
        }), end="")
        print(json.dumps(sample.to_dict(), ensure_ascii=False)[:120] + "...")
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
