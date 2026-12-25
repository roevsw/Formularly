"""Shared helpers for the eqopen test suite."""
from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

def make_workdir(testcase) -> Path:
    path = Path(tempfile.mkdtemp(prefix="case-"))
    testcase.addCleanup(lambda: shutil.rmtree(path, ignore_errors=True))
    return path


@contextlib.contextmanager
def isolated_env(base: Path) -> Iterator[Path]:
    keys = (
        "FORMULARLY_CONFIG_DIR", "FORMULARLY_RUNTIME_DIR", "FORMULARLY_HOME",
        "FORMULARLY_TLS_DIR", "FORMULARLY_TEMP_DIR", "FORMULARLY_DATA_DIR",
        "FORMULARLY_CACHE_DIR", "FORMULARLY_LOG_DIR",
    )
    previous = {key: os.environ.get(key) for key in keys}
    os.environ["FORMULARLY_CONFIG_DIR"] = str(base / "config")
    os.environ["FORMULARLY_RUNTIME_DIR"] = str(base / "run")
    os.environ["FORMULARLY_HOME"] = str(base / "state")
    os.environ["FORMULARLY_TLS_DIR"] = str(base / "certificates")
    os.environ["FORMULARLY_TEMP_DIR"] = str(base / "tmp")
    os.environ["FORMULARLY_DATA_DIR"] = str(base / "data")
    os.environ["FORMULARLY_CACHE_DIR"] = str(base / "cache")
    os.environ["FORMULARLY_LOG_DIR"] = str(base / "logs")
    try:
        yield base
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def repo_root() -> Path:
    """Locate the Formularly checkout that contains this directory."""
    for folder in [ROOT] + list(ROOT.parents):
        if (folder / "equation_editor" / "server.py").exists() and (folder / "app" / "js" / "app.js").exists():
            return folder
    return ROOT.parent.parent.parent
