"""Locate Formularly's bundled web app, Office pages and reference data.

A source checkout keeps ``app/``, ``office/`` and ``data/`` beside the
``equation_editor`` package.  Wheels built with ``setup.py`` copy those
folders into ``equation_editor/_bundled`` so an installed copy runs without
the repository.  ``FORMULARLY_RESOURCE_ROOT`` points at another directory
with the same layout, for example a separately unpacked resource archive.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

PACKAGE_DIR = Path(__file__).resolve().parent
BUNDLED_DIR = PACKAGE_DIR / "_bundled"


def _is_resource_root(path: Path) -> bool:
    return (path / "app" / "index.html").is_file() and (path / "data").is_dir()


def resource_root() -> Path:
    """Return the directory that holds ``app/``, ``office/`` and ``data/``."""
    override = os.environ.get("FORMULARLY_RESOURCE_ROOT")
    if override:
        candidate = Path(override).expanduser()
        if _is_resource_root(candidate):
            return candidate.resolve()
    if _is_resource_root(BUNDLED_DIR):
        return BUNDLED_DIR
    source_root = PACKAGE_DIR.parent
    if _is_resource_root(source_root):
        return source_root
    # Layouts that ship only the data folder inside the package.
    if (PACKAGE_DIR / "data").is_dir():
        return PACKAGE_DIR
    return BUNDLED_DIR if BUNDLED_DIR.is_dir() else source_root


def resource_path(*parts: str) -> Path:
    """Return an absolute path below :func:`resource_root`."""
    return resource_root().joinpath(*parts)


def resource_candidates(*relative_paths: str) -> List[Path]:
    """Return candidate paths for *relative_paths* in lookup order."""
    root = resource_root()
    out: List[Path] = []
    for relative in relative_paths:
        candidate = root.joinpath(*relative.split("/"))
        if candidate not in out:
            out.append(candidate)
    return out


def find_resource(*relative_paths: str) -> Optional[Path]:
    """Return the first existing file among *relative_paths*, else ``None``."""
    for candidate in resource_candidates(*relative_paths):
        if candidate.is_file():
            return candidate
    return None
