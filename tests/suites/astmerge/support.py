"""Shared helpers for the astmerge tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _find_repo(start: Path) -> Path:
    for candidate in (start, *start.parents):
        if (candidate / 'app' / 'js' / 'core' / 'ast.js').exists():
            return candidate
    return start


REPO_ROOT = _find_repo(Path(__file__).resolve().parent)

for _candidate in (ROOT, ROOT / 'equation_editor', REPO_ROOT, REPO_ROOT / 'equation_editor'):
    _text = str(_candidate)
    if _candidate.is_dir() and _text not in sys.path:
        sys.path.insert(0, _text)

if (ROOT / 'astmerge').is_dir():
    MODULE = 'astmerge'
elif (REPO_ROOT / 'equation_editor' / 'astmerge').is_dir():
    MODULE = 'equation_editor.astmerge'
else:
    MODULE = 'astmerge'


def repo_file(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)


def load_repo_json(*parts: str):
    path = repo_file(*parts)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def math_doc(*children, style='display'):
    return {'version': 1, 'type': 'math', 'style': style, 'children': list(children)}


def ch(value, role=None, **extra):
    node = {'type': 'char', 'value': value}
    if role is not None:
        node['role'] = role
    node.update(extra)
    return node


def frac(num, den, **props):
    return {'type': 'template', 'template': 'frac',
            'slots': [list(num), list(den)], 'props': dict(props)}
