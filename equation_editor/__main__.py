"""CLI entry point for Formularly."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def _prog_name() -> str:
    name = Path(sys.argv[0]).name.lower()
    return 'formularly' if name.startswith('formularly') else 'equation_editor'


def main(argv=None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] in ('--version', '-V'):
        print(f'Formularly {__version__}')
        return 0
    # Dispatch passthrough subcommands before argparse so flags like --stdio
    # and --format are forwarded intact.
    if raw and raw[0] == 'mcp':
        from .mcp_server import main as mcp_main
        return mcp_main(raw[1:])
    # Windows pipes and redirected output use a legacy code page that cannot encode ✓, → and similar.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')
    if raw and raw[0] in ('export', 'inspect', 'validate', 'renumber', 'format', 'reconcile'):
        from .documents import main as doc_main
        return doc_main(raw[0], raw[1:])
    if raw and raw[0] == 'library':
        from .eq_library.cli import main as library_main
        return library_main(raw[1:])
    if raw and raw[0] == 'selftest':
        from .selftest import run_selftest
        return run_selftest()
    if raw and raw[0] == 'tdl':
        from .tdl.cli import main as tdl_main
        return tdl_main(raw[1:])
    if raw and raw[0] == 'open':
        from .handoff import main as open_main
        return open_main(raw[1:])
    ap = argparse.ArgumentParser(prog=_prog_name(), description='Formularly — math & chemistry equation editor')
    sub = ap.add_subparsers(dest='cmd')
    s = sub.add_parser('serve', help='Run the web app + API server')
    s.add_argument('--host', default='127.0.0.1')
    s.add_argument('--port', type=int, default=8000)
    s.add_argument('--https', action='store_true', help='Serve HTTPS with a local development certificate')
    s.add_argument('--open', action='store_true', help='Open the app in the default browser')
    s.add_argument('--no-browser', action='store_true', help='Start without opening a browser window')
    s.add_argument('--mcp-port', type=int, default=None, help='Also expose MCP HTTP on this port')
    s.add_argument('--quiet', action='store_true', help='Suppress request logging')
    sub.add_parser('mcp', help='Run the MCP server on stdio (use --http for HTTP)').add_argument('args', nargs=argparse.REMAINDER)
    for name in ('export', 'inspect', 'validate', 'renumber', 'format', 'reconcile'):
        p = sub.add_parser(name, help=f'{name} a .docx/.pptx document')
        p.add_argument('rest', nargs=argparse.REMAINDER)
    sub.add_parser('selftest', help='Run quick self-tests').add_argument('rest', nargs=argparse.REMAINDER)
    sub.add_parser('open', help='Open an equation or formularly:// address in a running window').add_argument('rest', nargs=argparse.REMAINDER)
    sub.add_parser('library', help='Local equation library (revisions, search, ETags)').add_argument('rest', nargs=argparse.REMAINDER)
    sub.add_parser('tdl', help='Translate equations with user-supplied TDL translator files').add_argument('args', nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.cmd == 'serve':
        from .server import serve
        return serve(host=args.host, port=args.port, use_https=args.https, open_browser=args.open and not args.no_browser, mcp_port=args.mcp_port, quiet=args.quiet)
    if args.cmd == 'mcp':
        from .mcp_server import main as mcp_main
        return mcp_main(args.args)
    if args.cmd in ('export', 'inspect', 'validate', 'renumber', 'format', 'reconcile'):
        from .documents import main as doc_main
        return doc_main(args.cmd, args.rest)
    if args.cmd == 'selftest':
        from .selftest import run_selftest
        return run_selftest()
    if args.cmd == 'library':
        from .eq_library.cli import main as library_main
        return library_main(args.rest)
    if args.cmd == 'tdl':
        from .tdl.cli import main as tdl_main
        return tdl_main(args.args)
    ap.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
