"""Command-line interface for the astmerge package.

Usage::

    python -m astmerge hash equation.json
    python -m astmerge validate equation.json
    python -m astmerge equal a.json b.json
    python -m astmerge diff before.json after.json
    python -m astmerge merge base.json ours.json theirs.json [--policy ours]

Input files hold a Formularly AST, a list of nodes, or an ``.eqe`` wrapper
with an ``ast`` field.  ``-`` reads JSON from standard input.  Reports are
printed as UTF-8 JSON; ``validate``, ``equal`` and ``merge`` exit non-zero when
the check fails or a conflict remains.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .canonical import canonical_hash, normalize_ast, validate_ast
from .diff import diff_ast
from .merge import merge3
from .semantic import semantic_hash, semantically_equal


def _read_json(path: str) -> Any:
    if path == '-':
        return json.loads(sys.stdin.read())
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _load_ast(path: str) -> Any:
    value = _read_json(path)
    if isinstance(value, dict) and isinstance(value.get('ast'), dict):
        return value['ast']
    return value


def _emit(payload: Any) -> None:
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='astmerge', description='Formularly AST comparison and merge tools')
    sub = parser.add_subparsers(dest='command', required=True)

    p_hash = sub.add_parser('hash', help='print canonical and semantic hashes')
    p_hash.add_argument('file')
    p_hash.add_argument('--include-style', action='store_true')

    p_validate = sub.add_parser('validate', help='validate AST structure')
    p_validate.add_argument('file')

    p_equal = sub.add_parser('equal', help='compare two equations semantically')
    p_equal.add_argument('first')
    p_equal.add_argument('second')
    p_equal.add_argument('--include-style', action='store_true')

    p_diff = sub.add_parser('diff', help='structural diff between two equations')
    p_diff.add_argument('before')
    p_diff.add_argument('after')
    p_diff.add_argument('--canonical', action='store_true',
                        help='compare canonical trees including presentation attributes')
    p_diff.add_argument('--include-style', action='store_true')

    p_merge = sub.add_parser('merge', help='three-way merge of two edits')
    p_merge.add_argument('base')
    p_merge.add_argument('ours')
    p_merge.add_argument('theirs')
    p_merge.add_argument('--policy', choices=('ours', 'theirs', 'base'), default='ours')

    args = parser.parse_args(argv)

    if args.command == 'hash':
        ast = _load_ast(args.file)
        _emit({
            'canonical_hash': canonical_hash(ast),
            'semantic_hash': semantic_hash(ast, include_style=args.include_style),
        })
        return 0

    if args.command == 'validate':
        report = validate_ast(_load_ast(args.file))
        _emit(report)
        return 0 if report.get('ok') else 1

    if args.command == 'equal':
        left = _load_ast(args.first)
        right = _load_ast(args.second)
        equal = semantically_equal(left, right, include_style=args.include_style)
        _emit({
            'equal': equal,
            'canonical_equal': canonical_hash(left) == canonical_hash(right),
            'semantic_hash': semantic_hash(left, include_style=args.include_style),
        })
        return 0 if equal else 1

    if args.command == 'diff':
        result = diff_ast(_load_ast(args.before), _load_ast(args.after),
                          semantic=not args.canonical, include_style=args.include_style)
        _emit(result)
        return 0

    if args.command == 'merge':
        result = merge3(_load_ast(args.base), _load_ast(args.ours), _load_ast(args.theirs),
                        policy=args.policy)
        _emit(result)
        return 0 if result.get('ok') else 1

    return 2


if __name__ == '__main__':
    raise SystemExit(main())
