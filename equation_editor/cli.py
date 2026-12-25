"""Console entry point for the installed ``formularly`` command.

``formularly`` without a subcommand starts the local server and opens the
browser.  Every ``equation_editor`` subcommand (serve, selftest, mcp, export,
inspect, validate, renumber, format, reconcile) is accepted unchanged.
"""
from __future__ import annotations

import sys

from . import __version__


def main(argv=None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] in ('--version', '-V'):
        print(f'Formularly {__version__}')
        return 0
    if not raw:
        raw = ['serve', '--open']
    elif raw[0] == 'serve' and '--open' not in raw and '--no-browser' not in raw:
        raw.append('--open')
    from .__main__ import main as cli_main
    return cli_main(raw)


if __name__ == '__main__':
    raise SystemExit(main())
