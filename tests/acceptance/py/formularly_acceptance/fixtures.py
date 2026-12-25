"""Loader for the JSON fixture suite."""

from __future__ import annotations

import json
from pathlib import Path

from .schema import validate_suite_data

__all__ = ["PACKAGE_ROOT", "DEFAULT_SUITE_DIR", "load_suite"]

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SUITE_DIR = PACKAGE_ROOT / "fixtures"


def _read_json(file_path: Path):
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"Cannot read {file_path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {file_path}: {exc}") from exc


def load_suite(suite_dir=None):
    directory = Path(suite_dir).resolve() if suite_dir else DEFAULT_SUITE_DIR
    manifest = _read_json(directory / "manifest.json")
    files = {}
    for name in manifest.get("files", []):
        files[name] = _read_json(directory / name)
    properties = _read_json(directory / manifest["properties"]) if manifest.get("properties") else []
    benchmarks = _read_json(directory / manifest["benchmarks"]) if manifest.get("benchmarks") else []
    parity = _read_json(directory / manifest["parity"]) if manifest.get("parity") else None
    suite = {
        "dir": str(directory),
        "manifest": manifest,
        "files": files,
        "properties": properties,
        "benchmarks": benchmarks,
        "parity": parity,
    }
    suite["validation_errors"] = validate_suite_data(suite)
    cases = []
    for name in manifest.get("files", []):
        group = name[:-5] if name.endswith(".json") else name
        for test_case in files.get(name, []):
            item = dict(test_case)
            item["file"] = name
            item["group"] = test_case.get("group", group)
            cases.append(item)
    suite["cases"] = cases
    return suite
