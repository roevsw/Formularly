"""Locate the repository's ``eqrender`` engine from either layout.

The module works both when it is vendored as ``equation_editor/eqrender/eqpic``
and when it is imported from a checkout root or a standalone directory next to
the repository.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType


def _vendor_import(name: str) -> ModuleType | None:
    pkg = __package__ or ""
    if pkg.endswith(".eqpic"):
        try:
            return importlib.import_module(pkg[:-len(".eqpic")] + "." + name)
        except ImportError:
            return None
    return None


def _ensure_repo_root() -> bool:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "equation_editor" / "eqrender" / "layout.py").exists():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return True
    return False


def load(name: str) -> ModuleType:
    """Import ``eqrender.<name>`` (layout, fonts, mathml, omml, ...)."""
    vendored = _vendor_import(name)
    if vendored is not None:
        return vendored
    try:
        return importlib.import_module(f"equation_editor.eqrender.{name}")
    except ImportError:
        if not _ensure_repo_root():
            raise
        return importlib.import_module(f"equation_editor.eqrender.{name}")


def load_eqbridge(name: str) -> ModuleType:
    """Import ``eqbridge.<name>`` (used for AST/latex -> OMML conversion)."""
    try:
        return importlib.import_module(f"equation_editor.eqbridge.{name}")
    except ImportError:
        if not _ensure_repo_root():
            raise
        return importlib.import_module(f"equation_editor.eqbridge.{name}")


def load_editor(name: str) -> ModuleType:
    """Import a top-level ``equation_editor.<name>`` module (e.g. ast_bridge)."""
    try:
        return importlib.import_module(f"equation_editor.{name}")
    except ImportError:
        if not _ensure_repo_root():
            raise
        return importlib.import_module(f"equation_editor.{name}")
