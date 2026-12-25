#!/usr/bin/env python3
"""Audit Formularly packaging outputs for consistency and release readiness.

The checker runs on Windows, macOS and Linux with the Python standard library.
It inspects a source checkout, an extracted release directory or a release zip
archive and reports PASS/FAIL/WARN/SKIP findings for:

* version metadata in every file that declares the product version;
* Python and Node package metadata, requirements and package data;
* Office add-in and LibreOffice extension manifests and their local assets;
* built distribution archives under dist/ against their sources;
* installer, launcher and build scripts (PowerShell, batch, shell, desktop
  entries, macOS property lists, PyInstaller specs, workflow files);
* release archive layout, hygiene, permissions, encoding and size limits.

Exit status is 0 when nothing failed, 1 when at least one check failed, and 2
for usage errors or an unreadable input path. Use --strict to treat warnings
as failures.
"""
from __future__ import annotations

import argparse
import ast
import configparser
import fnmatch
import gzip
import io
import json
import lzma
import os
import plistlib
import posixpath
import re
import shutil
import stat
import struct
import subprocess
import tarfile
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

try:  # Python 3.11+
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef,import-not-found]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

try:
    from packaging.requirements import Requirement as _PkgRequirement
except Exception:  # pragma: no cover - optional dependency
    _PkgRequirement = None  # type: ignore[assignment]

try:
    import yaml as _yaml
except Exception:  # pragma: no cover - optional dependency
    _yaml = None  # type: ignore[assignment]

DEFAULT_TARGET_VERSION = "0.4.1.0"
DEFAULT_PREVIOUS_VERSION = "0.4.0.1"
DEFAULT_MAX_ARTIFACT_MB = 50.0

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"
SKIP = "SKIP"

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".icns", ".webp",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".pdf", ".ps",
    ".docx", ".pptx", ".xlsx", ".doc", ".ppt", ".xls", ".odt", ".ods",
    ".oxt", ".zip", ".whl", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".pyc", ".pyo",
    ".class", ".jar", ".wasm", ".msi", ".dmg", ".appimage", ".deb", ".rpm",
    ".p12", ".pfx", ".der", ".cer", ".crt", ".key", ".pem",
}

# Directories never descended into while snapshotting. Presence of the
# directory itself is still recorded so release hygiene can flag it.
SKIP_WALK_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".nox", ".eggs",
    ".work", ".cache", ".npm", ".yarn",
    ".idea", ".vscode", "htmlcov", ".nyc_output",
}

# Path segments that must not appear anywhere in a release archive.
FORBIDDEN_SEGMENTS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", ".nox", ".eggs", ".venv", "venv",
    ".work", ".cache", ".npm", ".yarn", ".idea",
    ".vscode", "htmlcov", ".nyc_output",
}

FORBIDDEN_SUFFIXES = {
    ".pyc", ".pyo", ".swp", ".swo", ".orig", ".rej", ".coverage", ".log",
}

FORBIDDEN_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", ".env"}

TEXT_EXTENSIONS = {
    ".py", ".pyi", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".html",
    ".htm", ".css", ".scss", ".json", ".json5", ".xml", ".xcu", ".xhtml",
    ".plist", ".md", ".txt", ".rst", ".toml", ".ini", ".cfg", ".yaml", ".yml",
    ".sh", ".bash", ".zsh", ".command", ".ps1", ".psm1", ".psd1", ".cmd",
    ".bat", ".desktop", ".spec", ".service", ".gs", ".tex", ".eqe", ".gitignore",
    ".csv", ".tsv", ".sql", ".c", ".h", ".cpp", ".cs", ".java", ".m",
}

VERSION_SOURCES: list[tuple[str, str, Optional[str], bool, str]] = [
    ("package.json", "json_version", None, True, "package.json version"),
    ("desktop/package.json", "json_version", None, True, "desktop/package.json version"),
    ("equation_editor/__init__.py", "regex", r"__version__\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/__init__.py __version__"),
    ("equation_editor/eqbridge/__init__.py", "regex", r"__version__\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/eqbridge/__init__.py __version__"),
    ("equation_editor/eqgraph/mcp.py", "regex", r"SERVER_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/eqgraph/mcp.py SERVER_VERSION"),
    ("equation_editor/handwriting_pipeline/__init__.py", "regex", r"__version__\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/handwriting_pipeline/__init__.py __version__"),
    ("equation_editor/handwriting_pipeline/providers.py", "regex", r"PROVIDER_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/handwriting_pipeline/providers.py PROVIDER_VERSION"),
    ("equation_editor/latexcodec/__init__.py", "regex", r"__version__\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/latexcodec/__init__.py __version__"),
    ("equation_editor/latexcodec/cli.py", "regex", r"latexcodec\s+(\d+\.\d+\.\d+\.\d+)", True, "equation_editor/latexcodec/cli.py --version string"),
    ("equation_editor/latexcodec/mcp_handlers.py", "regex", r"SERVER_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/latexcodec/mcp_handlers.py SERVER_VERSION"),
    ("equation_editor/mcp_server.py", "regex", r"SERVER_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/mcp_server.py SERVER_VERSION"),
    ("equation_editor/calc_engine.py", "regex", r"^VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/calc_engine.py VERSION"),
    ("equation_editor/kinetics.py", "regex", r"KINETICS_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/kinetics.py KINETICS_VERSION"),
    ("equation_editor/oxidation.py", "regex", r"__version__\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/oxidation.py __version__"),
    ("equation_editor/reaction_predict.py", "regex", r"__version__\s*=\s*['\"]([^'\"]+)['\"]", True, "equation_editor/reaction_predict.py __version__"),
    ("app/js/core/calc-engine.js", "regex", r"\bVERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "app/js/core/calc-engine.js VERSION"),
    ("app/js/core/kinetics.js", "regex", r"KINETICS_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "app/js/core/kinetics.js KINETICS_VERSION"),
    ("app/js/core/reaction-predict.js", "regex", r"\bVERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "app/js/core/reaction-predict.js VERSION"),
    ("app/js/core/reaction.js", "regex", r"REACTION_ENGINE_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "app/js/core/reaction.js REACTION_ENGINE_VERSION"),
    ("app/js/ui/calculator-keypad.js", "regex", r"KEYPAD_VERSION\s*=\s*['\"]([^'\"]+)['\"]", True, "app/js/ui/calculator-keypad.js KEYPAD_VERSION"),
    ("app/sw.js", "regex", r"CACHE\s*=\s*['\"]formularly-v([^'\"]+)['\"]", True, "app/sw.js cache name"),
    ("app/index.html", "regex", r"\bv(\d+\.\d+\.\d+\.\d+)\b", True, "app/index.html footer version"),
    ("office/word-addin/manifest.xml", "xml_element:Version", None, True, "office/word-addin/manifest.xml Version"),
    ("office/powerpoint-addin/manifest.xml", "xml_element:Version", None, True, "office/powerpoint-addin/manifest.xml Version"),
    ("integrations/libreoffice/description.xml", "xml_attr:version@value", None, True, "integrations/libreoffice/description.xml version"),
]

OFFICE_MANIFESTS = [
    ("office/word-addin/manifest.xml", "Document"),
    ("office/powerpoint-addin/manifest.xml", "Presentation"),
]

DESKTOP_TARGETS = {
    "linux": ["AppImage", "deb"],
    "win": ["nsis", "portable"],
    "mac": ["dmg", "zip"],
}

DELIVERY_REQUIRED = [
    "README.md", "LICENSE", "package.json",
    "desktop/package.json", "desktop/main.js",
    "app/index.html", "app/sw.js",
    "office/word-addin/manifest.xml", "office/word-addin/taskpane.html",
    "office/powerpoint-addin/manifest.xml", "office/powerpoint-addin/taskpane.html",
    "integrations/libreoffice/description.xml",
    "docs/TESTING.md", "docs/LIMITATIONS.md", "docs/WORD-POWERPOINT.md",
]

DELIVERY_EXPECTED = [
    "THIRD_PARTY_NOTICES.md", "requirements-dev.txt", "Makefile",
    "docs/FILE-FORMAT.md", "docs/FEATURE-MATRIX.md", "docs/ARCHITECTURE.md",
    "examples/quadratic-formula.eqe", "examples/quadratic-formula.docx",
    "examples/equation-samples.docx", "examples/equation-samples.pptx",
    "dist/formularly-word-addin.zip", "dist/formularly-powerpoint-addin.zip",
    "dist/formularly-office-addins.zip", "dist/formularly-libreoffice.oxt",
]

DIST_ARCHIVES = {
    "dist/formularly-word-addin.zip": {
        "kind": "addin",
        "host": "word-addin",
        "root_layout": True,
    },
    "dist/formularly-powerpoint-addin.zip": {
        "kind": "addin",
        "host": "powerpoint-addin",
        "root_layout": True,
    },
    "dist/formularly-office-addins.zip": {
        "kind": "office-all",
        "root_layout": False,
    },
    "dist/formularly-libreoffice.oxt": {
        "kind": "libreoffice",
        "root_layout": False,
    },
}

JS_IMPORT_PATTERNS = [
    re.compile(r"""(?:^|[;\n])\s*(?:import|export)\s+(?:type\s+)?(?:[^;'"]*?\s+from\s+)?['"]([^'"]+)['"]""", re.MULTILINE),
    re.compile(r"""\bimport\s*\(\s*['"]([^'"]+)['"]\s*\)"""),
]
HTML_REF_PATTERN = re.compile(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _local_attr(name: str) -> str:
    return name.rsplit("}", 1)[-1] if "}" in name else name


def _is_binary_path(rel: str) -> bool:
    return posixpath.splitext(rel)[1].lower() in BINARY_EXTENSIONS


def _is_text_path(rel: str) -> bool:
    ext = posixpath.splitext(rel)[1].lower()
    if ext in TEXT_EXTENSIONS:
        return True
    name = posixpath.basename(rel)
    return name in {".gitignore", ".gitattributes", ".editorconfig", "LICENSE", "Makefile", "Dockerfile", "Pipfile"}


def _is_ignored_source_path(rel: str) -> bool:
    parts = rel.split("/")
    if any(part in SKIP_WALK_DIRS for part in parts[:-1]):
        return True
    if any(part.endswith(".egg-info") for part in parts):
        return True
    if parts[-1].endswith((".pyc", ".pyo")):
        return True
    return False


@dataclass
class Entry:
    path: str
    size: int
    mode: Optional[int]
    compress_size: Optional[int] = None
    is_dir: bool = False
    is_symlink: bool = False
    raw_name: str = ""


class Snapshot:
    """Read-only view over a directory tree or a zip archive."""

    def __init__(self, label: str, kind: str):
        self.label = label
        self.kind = kind  # "dir" or "zip"
        self.entries: dict[str, Entry] = {}
        self.raw_names: list[str] = []
        self.duplicates: list[str] = []
        self.crc_bad: list[str] = []
        self.encrypted: list[str] = []
        self._zip: Optional[zipfile.ZipFile] = None
        self._zip_compressed_total = 0
        self._zip_uncompressed_total = 0

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()
            self._zip = None

    def files(self) -> list[str]:
        return sorted(p for p, e in self.entries.items() if not e.is_dir)

    def read_bytes(self, path: str) -> bytes:
        entry = self.entries[path]
        if self._zip is not None:
            return self._zip.read(entry.raw_name or path)
        return (Path(self.label) / entry.path).read_bytes()

    def read_text(self, path: str, errors: str = "replace") -> str:
        return self.read_bytes(path).decode("utf-8", errors)

    @property
    def compressed_total(self) -> int:
        return self._zip_compressed_total

    @property
    def uncompressed_total(self) -> int:
        return self._zip_uncompressed_total


HIDDEN_WALK_ALLOW = {".github", ".well-known", ".config"}


def _should_skip_walk(name: str) -> bool:
    if name in SKIP_WALK_DIRS:
        return True
    if name.startswith(".venv") or name.startswith("venv"):
        return True
    if name.startswith(".") and name not in HIDDEN_WALK_ALLOW:
        return True
    return False


def snapshot_dir(root: Path) -> Snapshot:
    root = root.resolve()
    snap = Snapshot(str(root), "dir")
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        rel = current.relative_to(root).as_posix()
        if rel == ".":
            rel = ""
        keep: list[str] = []
        for name in sorted(dirnames):
            child = current / name
            child_rel = f"{rel}/{name}" if rel else name
            if child.is_symlink():
                snap.entries[child_rel] = Entry(child_rel, 0, None, is_dir=True, is_symlink=True, raw_name=child_rel)
                continue
            snap.entries[child_rel] = Entry(child_rel, 0, None, is_dir=True, raw_name=child_rel)
            if _should_skip_walk(name):
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            child = current / name
            child_rel = f"{rel}/{name}" if rel else name
            try:
                st = child.lstat()
            except OSError:
                continue
            is_link = stat.S_ISLNK(st.st_mode)
            mode = stat.S_IMODE(st.st_mode)
            size = 0 if is_link else int(getattr(st, "st_size", 0))
            snap.entries[child_rel] = Entry(child_rel, size, mode, is_symlink=is_link, raw_name=child_rel)
    return snap


def snapshot_zip(archive: Path) -> Snapshot:
    archive = archive.resolve()
    snap = Snapshot(str(archive), "zip")
    zf = zipfile.ZipFile(archive)
    snap._zip = zf
    seen: set[str] = set()
    for info in zf.infolist():
        raw = info.filename
        snap.raw_names.append(raw)
        if raw in seen:
            snap.duplicates.append(raw)
        seen.add(raw)
        if info.flag_bits & 0x1:
            snap.encrypted.append(raw)
        normalized = raw.replace("\\", "/")
        is_dir = normalized.endswith("/")
        clean = normalized.rstrip("/")
        if not clean:
            continue
        mode = (info.external_attr >> 16) & 0o7777
        is_link = stat.S_ISLNK(info.external_attr >> 16)
        snap._zip_compressed_total += int(info.compress_size)
        snap._zip_uncompressed_total += int(info.file_size)
        snap.entries[clean] = Entry(
            clean, int(info.file_size), mode, compress_size=int(info.compress_size),
            is_dir=is_dir, is_symlink=is_link, raw_name=raw,
        )
    bad = zf.testzip()
    if bad:
        snap.crc_bad.append(bad)
    return snap


def detect_project_prefix(snap: Snapshot) -> str:
    files = set(snap.files())
    if "pyproject.toml" in files or "package.json" in files:
        return ""
    tops = {p.split("/", 1)[0] for p in files if "/" in p}
    candidates = [t for t in sorted(tops) if f"{t}/pyproject.toml" in files or f"{t}/package.json" in files]
    if len(candidates) == 1:
        return candidates[0] + "/"
    return ""


class ProjectView:
    def __init__(self, snap: Snapshot, prefix: str = ""):
        self.snap = snap
        self.prefix = prefix

    def _full(self, rel: str) -> str:
        return self.prefix + rel

    def exists(self, rel: str) -> bool:
        full = self._full(rel)
        if full in self.snap.entries:
            return True
        prefix = full.rstrip("/") + "/"
        return any(path.startswith(prefix) for path in self.snap.entries)

    def is_dir(self, rel: str) -> bool:
        full = self._full(rel)
        entry = self.snap.entries.get(full)
        if entry is not None:
            return entry.is_dir
        prefix = full.rstrip("/") + "/"
        return any(path.startswith(prefix) for path in self.snap.entries)

    def mode(self, rel: str) -> Optional[int]:
        entry = self.snap.entries.get(self._full(rel))
        return entry.mode if entry else None

    def read_bytes(self, rel: str) -> bytes:
        return self.snap.read_bytes(self._full(rel))

    def read_text(self, rel: str, errors: str = "replace") -> str:
        return self.snap.read_text(self._full(rel), errors=errors)

    def local_path(self, rel: str) -> Optional[Path]:
        if self.snap.kind != "dir":
            return None
        return Path(self.snap.label) / self._full(rel)

    def files(self, include_ignored: bool = False) -> list[str]:
        out: list[str] = []
        for path, entry in self.snap.entries.items():
            if entry.is_dir or not path.startswith(self.prefix):
                continue
            rel = path[len(self.prefix):]
            if not include_ignored and _is_ignored_source_path(rel):
                continue
            out.append(rel)
        return sorted(out)

    def dirs(self) -> list[str]:
        out = []
        for path, entry in self.snap.entries.items():
            if entry.is_dir and path.startswith(self.prefix):
                rel = path[len(self.prefix):]
                if rel and not _is_ignored_source_path(rel + "/x"):
                    out.append(rel)
        return sorted(out)


@dataclass
class Options:
    target_version: str = DEFAULT_TARGET_VERSION
    previous_version: Optional[str] = DEFAULT_PREVIOUS_VERSION
    layout: str = "auto"
    strict: bool = False
    verbose: bool = False
    max_artifact_mb: float = DEFAULT_MAX_ARTIFACT_MB
    artifacts: list[str] = field(default_factory=list)
    only: list[str] = field(default_factory=list)


@dataclass
class Finding:
    check: str
    status: str
    message: str
    path: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"check": self.check, "status": self.status, "message": self.message, "path": self.path}


@dataclass
class Check:
    id: str
    description: str
    fn: Callable[["Context"], Iterable[Finding]]
    group: str = "general"
    delivery_only: bool = False


REGISTRY: list[Check] = []


def check(cid: str, description: str, *, group: str = "general", delivery_only: bool = False):
    def decorator(fn: Callable[["Context"], Iterable[Finding]]):
        REGISTRY.append(Check(cid, description, fn, group, delivery_only))
        return fn
    return decorator


def _finding(check_id: str, status: str, message: str, path: str = "") -> Finding:
    return Finding(check_id, status, message, path)


def _find_tool(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    if name == "node":
        suffix = ".exe" if os.name == "nt" else ""
        candidates = [Path.home() / ".local" / "node" / "bin" / f"node{suffix}"]
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(variable)
            if base:
                candidates.append(Path(base) / "nodejs" / "node.exe")
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
    return None


class Context:
    def __init__(self, snap: Snapshot, options: Options, source_label: str):
        self.snap = snap
        self.options = options
        self.source_label = source_label
        self.prefix = detect_project_prefix(snap)
        self.view = ProjectView(snap, self.prefix)
        self.target = options.target_version
        self.layout = self._resolve_layout()
        self.tools = {
            name: _find_tool(name)
            for name in ("bash", "node", "desktop-file-validate", "pwsh", "powershell", "git")
        }

    def _resolve_layout(self) -> str:
        if self.options.layout in ("repo", "delivery"):
            return self.options.layout
        if self.snap.kind == "zip":
            return "delivery"
        for path in self.snap.files():
            if "/" not in path and _is_changes_name(path):
                return "delivery"
        return "repo"


def _is_changes_name(name: str) -> bool:
    return bool(re.fullmatch(r"CHANGES(?:-[0-9][0-9A-Za-z._-]*)?\.md", name))


def _load_toml_bytes(data: bytes):
    if tomllib is None:
        return None
    return tomllib.loads(data.decode("utf-8"))


def _extract_version(view: ProjectView, path: str, kind: str, pattern: Optional[str]) -> Optional[str]:
    if kind == "toml_version":
        data = _load_toml_bytes(view.read_bytes(path))
        if data is not None:
            project = data.get("project", {})
            value = project.get("version") if isinstance(project, dict) else None
            return str(value) if value is not None else None
        text = view.read_text(path)
        block = re.search(r"(?ms)^\[project\]\s*(.*?)(?=^\[|\Z)", text)
        match = re.search(r"(?m)^version\s*=\s*['\"]([^'\"]+)['\"]", block.group(1) if block else text)
        return match.group(1) if match else None
    if kind == "json_version":
        data = json.loads(view.read_text(path))
        value = data.get("version") if isinstance(data, dict) else None
        return str(value) if value is not None else None
    if kind == "regex":
        assert pattern is not None
        match = re.search(pattern, view.read_text(path), re.MULTILINE)
        return match.group(1) if match else None
    if kind.startswith("xml_element:"):
        wanted = kind.split(":", 1)[1]
        root = ET.fromstring(view.read_bytes(path))
        for element in root.iter():
            if _local_name(element.tag) == wanted:
                return (element.text or "").strip()
        return None
    if kind.startswith("xml_attr:"):
        spec = kind.split(":", 1)[1]
        wanted, _, attr = spec.partition("@")
        root = ET.fromstring(view.read_bytes(path))
        for element in root.iter():
            if _local_name(element.tag) == wanted:
                return element.get(attr)
        return None
    raise ValueError(f"unknown version extractor {kind!r}")


# ---------------------------------------------------------------------------
# Version metadata
# ---------------------------------------------------------------------------

@check("version.authoritative", "Every declared version field matches the target release version", group="version")
def check_version_authoritative(ctx: Context) -> list[Finding]:
    findings: list[Finding] = []
    for path, kind, pattern, required, label in VERSION_SOURCES:
        if not ctx.view.exists(path):
            status = FAIL if required else WARN
            findings.append(_finding("version.authoritative", status, f"{label} is missing ({path})", path))
            continue
        try:
            version = _extract_version(ctx.view, path, kind, pattern)
        except Exception as exc:  # noqa: BLE001 - report malformed metadata as a finding
            findings.append(_finding("version.authoritative", FAIL, f"could not read {label}: {type(exc).__name__}: {exc}", path))
            continue
        if version is None:
            findings.append(_finding("version.authoritative", FAIL, f"no version value found in {label}", path))
        elif version != ctx.target:
            findings.append(_finding("version.authoritative", FAIL, f"{label} is {version}, expected {ctx.target}", path))
        else:
            findings.append(_finding("version.authoritative", PASS, f"{label} is {version}", path))
    return findings


@check("version.stale_references", "No leftover references to the previous release version", group="version")
def check_version_stale(ctx: Context) -> list[Finding]:
    previous = ctx.options.previous_version
    if not previous:
        return [_finding("version.stale_references", SKIP, "previous version scan disabled")]
    if previous == ctx.target:
        return [_finding("version.stale_references", SKIP, f"previous version equals target {ctx.target}")]
    authoritative = {item[0] for item in VERSION_SOURCES}
    needle = previous.encode("utf-8")
    hits: list[tuple[str, list[int]]] = []
    for rel in ctx.view.files():
        if rel in authoritative or _is_binary_path(rel):
            continue
        try:
            data = ctx.view.read_bytes(rel)
        except Exception:
            continue
        if needle not in data:
            continue
        text = data.decode("utf-8", "replace")
        lines = [index for index, line in enumerate(text.splitlines(), 1) if previous in line]
        if lines:
            hits.append((rel, lines))
    if not hits:
        return [_finding("version.stale_references", PASS, f"no references to {previous} outside version fields")]
    findings: list[Finding] = []
    for rel, lines in hits:
        shown = ", ".join(str(n) for n in lines[:8])
        more = " ..." if len(lines) > 8 else ""
        findings.append(_finding(
            "version.stale_references", WARN,
            f"still mentions {previous} at line(s) {shown}{more}; update it or confirm it is historical",
            rel,
        ))
    return findings


# ---------------------------------------------------------------------------
# Package metadata
# ---------------------------------------------------------------------------

@check("meta.pyproject", "pyproject.toml metadata, entry points and package data are valid", group="metadata")
def check_pyproject(ctx: Context) -> list[Finding]:
    cid = "meta.pyproject"
    path = "pyproject.toml"
    if not ctx.view.exists(path):
        return [_finding(cid, SKIP, "pyproject.toml is not part of this release", path)]
    try:
        data = _load_toml_bytes(ctx.view.read_bytes(path))
    except Exception as exc:
        return [_finding(cid, FAIL, f"pyproject.toml is not valid TOML: {exc}", path)]
    if data is None:
        return [_finding(cid, SKIP, "TOML parsing needs Python 3.11+ (tomllib) or the tomli module")]
    findings: list[Finding] = []
    project = data.get("project", {})
    if not isinstance(project, dict):
        return [_finding(cid, FAIL, "[project] table is missing", path)]
    for key in ("name", "version", "description", "readme", "requires-python", "license", "dependencies"):
        if key not in project:
            findings.append(_finding(cid, FAIL, f"[project].{key} is missing", path))
    name = project.get("name")
    if name != "formularly":
        findings.append(_finding(cid, WARN, f"[project].name is {name!r}; expected 'formularly'", path))
    readme = project.get("readme")
    if isinstance(readme, str) and not ctx.view.exists(readme):
        findings.append(_finding(cid, FAIL, f"[project].readme points to missing {readme}", path))
    requires = str(project.get("requires-python", ""))
    match = re.search(r">=\s*3\.(\d+)", requires)
    if match and int(match.group(1)) > 10:
        findings.append(_finding(cid, WARN, f"requires-python {requires!r} excludes Python 3.10, which the project supports", path))
    build = data.get("build-system", {})
    if not isinstance(build, dict) or build.get("build-backend") != "setuptools.build_meta":
        findings.append(_finding(cid, WARN, "build-system.build-backend is not setuptools.build_meta", path))
    elif not any("setuptools" in str(item) for item in build.get("requires", [])):
        findings.append(_finding(cid, WARN, "build-system.requires does not list setuptools", path))
    scripts = project.get("scripts", {})
    if not isinstance(scripts, dict) or not scripts:
        findings.append(_finding(cid, FAIL, "no [project.scripts] entry points declared", path))
    else:
        for script_name, target in sorted(scripts.items()):
            module, _, func = str(target).partition(":")
            rel = module.replace(".", "/") + ".py"
            init = module.replace(".", "/") + "/__init__.py"
            source_rel = rel if ctx.view.exists(rel) else (init if ctx.view.exists(init) else None)
            if source_rel is None:
                findings.append(_finding(cid, FAIL, f"entry point {script_name!r} targets missing module {module!r}", path))
                continue
            if not func:
                findings.append(_finding(cid, FAIL, f"entry point {script_name!r} has no function name ({target!r})", path))
                continue
            try:
                tree = ast.parse(ctx.view.read_text(source_rel))
            except SyntaxError as exc:
                findings.append(_finding(cid, FAIL, f"entry point module {source_rel} has a syntax error: {exc}", source_rel))
                continue
            names = {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
            if func not in names:
                findings.append(_finding(cid, FAIL, f"entry point {script_name!r} calls {func!r} but {source_rel} does not define it", source_rel))
            else:
                findings.append(_finding(cid, PASS, f"entry point {script_name!r} -> {module}:{func} resolves", source_rel))
    setuptools_cfg = data.get("tool", {}).get("setuptools", {}) if isinstance(data.get("tool"), dict) else {}
    includes = setuptools_cfg.get("packages", {}).get("find", {}).get("include", []) if isinstance(setuptools_cfg, dict) else []
    for pattern in includes:
        base = str(pattern).rstrip("*").rstrip(".")
        if base and not ctx.view.is_dir(base.replace(".", "/")):
            findings.append(_finding(cid, FAIL, f"packages.find.include pattern {pattern!r} matches no package directory", path))
    package_data = setuptools_cfg.get("package-data", {}) if isinstance(setuptools_cfg, dict) else {}
    if isinstance(package_data, dict):
        for package, patterns in sorted(package_data.items()):
            base_dir = str(package).replace(".", "/")
            if not ctx.view.is_dir(base_dir):
                findings.append(_finding(cid, FAIL, f"package-data refers to missing package directory {base_dir}/", path))
                continue
            package_files = [f[len(base_dir) + 1:] for f in ctx.view.files() if f.startswith(base_dir + "/")]
            for pattern in patterns or []:
                matched = [f for f in package_files if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(posixpath.basename(f), pattern)]
                if not matched:
                    findings.append(_finding(cid, WARN, f"package-data pattern {pattern!r} for {package} matches no files", path))
    if not findings:
        findings.append(_finding(cid, PASS, "pyproject.toml metadata, entry points and package data are consistent", path))
    return findings


def _parse_requirement_lines(text: str) -> tuple[list[tuple[str, str, int]], list[tuple[int, str]], list[tuple[int, str]]]:
    """Return (requirements, includes, errors) for a requirements file."""
    requirements: list[tuple[str, str, int]] = []
    includes: list[tuple[int, str]] = []
    errors: list[tuple[int, str]] = []
    for number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # Remove inline comments only when preceded by whitespace.
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        if not line:
            continue
        if line.startswith("-r ") or line.startswith("--requirement "):
            includes.append((number, line.split(None, 1)[1].strip()))
            continue
        if line.startswith(("-e ", "--editable ")):
            errors.append((number, f"editable requirement {line!r} is not portable for offline installs"))
            continue
        if line.startswith("-"):
            errors.append((number, f"unsupported option {line!r}"))
            continue
        if "://" in line or line.startswith(("git+", "file:", ".", "/", "\\")) or re.search(r"[A-Za-z]:\\", line):
            errors.append((number, f"non-index requirement {line!r} is not portable for offline installs"))
            continue
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(.*)$", line)
        if not match:
            errors.append((number, f"cannot parse requirement {line!r}"))
            continue
        name, spec = match.group(1), match.group(2).strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            errors.append((number, f"invalid package name in {line!r}"))
            continue
        if spec:
            if _PkgRequirement is not None:
                try:
                    _PkgRequirement(line)
                except Exception as exc:
                    errors.append((number, f"invalid requirement {line!r}: {exc}"))
                    continue
            elif not re.fullmatch(r"[<>=!~,.*0-9A-Za-z+_ -]+", spec):
                errors.append((number, f"invalid version specifier in {line!r}"))
                continue
        requirements.append((name, line, number))
    return requirements, includes, errors


def _pyproject_dependency_names(data: dict) -> set[str]:
    names: set[str] = set()
    project = data.get("project", {}) if isinstance(data, dict) else {}
    if not isinstance(project, dict):
        return names
    deps = project.get("dependencies", [])
    if isinstance(deps, list):
        for item in deps:
            match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", str(item))
            if match:
                names.add(_normalize_dist_name(match.group(1)))
    return names


def _pyproject_optional_names(data: dict) -> set[str]:
    names: set[str] = set()
    project = data.get("project", {}) if isinstance(data, dict) else {}
    if not isinstance(project, dict):
        return names
    optional = project.get("optional-dependencies", {})
    if isinstance(optional, dict):
        for values in optional.values():
            if isinstance(values, list):
                for item in values:
                    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", str(item))
                    if match:
                        names.add(_normalize_dist_name(match.group(1)))
    return names


def _normalize_dist_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@check("meta.requirements", "Requirements files are portable and agree with pyproject.toml", group="metadata")
def check_requirements(ctx: Context) -> list[Finding]:
    cid = "meta.requirements"
    findings: list[Finding] = []
    req_path = "requirements.txt"
    dev_path = "requirements-dev.txt"
    if not ctx.view.exists(req_path):
        if not ctx.view.exists(dev_path):
            return [_finding(cid, SKIP, "no requirements files in this release")]
        dev_reqs, dev_includes, dev_errors = _parse_requirement_lines(ctx.view.read_text(dev_path))
        for number, message in dev_errors:
            findings.append(_finding(cid, FAIL, f"requirements-dev.txt line {number}: {message}", dev_path))
        if dev_includes:
            findings.append(_finding(cid, WARN, f"requirements-dev.txt includes other files: {', '.join(name for _, name in dev_includes)}", dev_path))
        seen_dev: dict[str, int] = {}
        for name, _line, number in dev_reqs:
            key = _normalize_dist_name(name)
            if key in seen_dev:
                findings.append(_finding(cid, WARN, f"duplicate requirement {name!r} on lines {seen_dev[key]} and {number}", dev_path))
            else:
                seen_dev[key] = number
        if not findings:
            findings.append(_finding(cid, PASS, f"requirements-dev.txt parses with {len(dev_reqs)} development dependencies"))
        return findings
    req_text = ctx.view.read_text(req_path)
    requirements, includes, errors = _parse_requirement_lines(req_text)
    for number, message in errors:
        findings.append(_finding(cid, FAIL, f"requirements.txt line {number}: {message}", req_path))
    if includes:
        findings.append(_finding(cid, WARN, f"requirements.txt includes other files: {', '.join(name for _, name in includes)}", req_path))
    seen: dict[str, int] = {}
    for name, _line, number in requirements:
        key = _normalize_dist_name(name)
        if key in seen:
            findings.append(_finding(cid, WARN, f"duplicate requirement {name!r} on lines {seen[key]} and {number}", req_path))
        else:
            seen[key] = number
    if not requirements:
        findings.append(_finding(cid, FAIL, "requirements.txt lists no runtime dependencies", req_path))
    pyproject_data = None
    if ctx.view.exists("pyproject.toml"):
        try:
            pyproject_data = _load_toml_bytes(ctx.view.read_bytes("pyproject.toml"))
        except Exception:
            pyproject_data = None
    if pyproject_data is not None:
        core_names = _pyproject_dependency_names(pyproject_data)
        optional_names = _pyproject_optional_names(pyproject_data)
        req_names = set(seen)
        missing_from_pyproject = sorted(req_names - core_names - optional_names)
        for name in missing_from_pyproject:
            findings.append(_finding(cid, WARN, f"requirements.txt lists {name} but pyproject.toml does not declare it in dependencies or optional-dependencies", req_path))
        missing_from_requirements = sorted(core_names - req_names)
        for name in missing_from_requirements:
            findings.append(_finding(cid, WARN, f"pyproject.toml dependencies declare {name} but requirements.txt does not list it", "pyproject.toml"))
        if not missing_from_pyproject and not missing_from_requirements:
            findings.append(_finding(cid, PASS, f"requirements.txt and pyproject.toml dependencies declare the same {len(core_names)} packages"))
    else:
        optional_names = set()
        findings.append(_finding(cid, SKIP, "pyproject.toml dependency parity skipped (TOML parser unavailable)"))
    if ctx.view.exists(dev_path):
        dev_reqs, dev_includes, dev_errors = _parse_requirement_lines(ctx.view.read_text(dev_path))
        for number, message in dev_errors:
            findings.append(_finding(cid, FAIL, f"requirements-dev.txt line {number}: {message}", dev_path))
        include_names = {posixpath.basename(name) for _, name in dev_includes}
        if "requirements.txt" not in include_names:
            findings.append(_finding(cid, WARN, "requirements-dev.txt does not include -r requirements.txt", dev_path))
        else:
            findings.append(_finding(cid, PASS, "requirements-dev.txt includes requirements.txt"))
        if pyproject_data is not None:
            dev_names = {_normalize_dist_name(name) for name, _line, _number in dev_reqs}
            for name in sorted(dev_names - optional_names - set(seen)):
                findings.append(_finding(cid, WARN, f"requirements-dev.txt lists {name} but pyproject.toml optional-dependencies do not declare it", dev_path))
            for name in sorted(optional_names - dev_names - set(seen)):
                findings.append(_finding(cid, WARN, f"pyproject.toml optional-dependencies declare {name} but requirements-dev.txt does not list it", "pyproject.toml"))
    else:
        findings.append(_finding(cid, WARN, "requirements-dev.txt is missing", dev_path))
    if not findings:
        findings.append(_finding(cid, PASS, f"requirements.txt parses with {len(requirements)} runtime dependencies"))
    return findings


def _glob_matches(view: ProjectView, pattern: str) -> bool:
    for rel in view.files():
        if fnmatch.fnmatch(rel, pattern):
            return True
        if "/" not in pattern and fnmatch.fnmatch(posixpath.basename(rel), pattern):
            return True
    return False


@check("meta.package_json", "Root package.json scripts and engines are cross-platform", group="metadata")
def check_package_json(ctx: Context) -> list[Finding]:
    cid = "meta.package_json"
    path = "package.json"
    if not ctx.view.exists(path):
        return [_finding(cid, FAIL, "package.json is missing", path)]
    try:
        data = json.loads(ctx.view.read_text(path))
    except Exception as exc:
        return [_finding(cid, FAIL, f"package.json is not valid JSON: {exc}", path)]
    findings: list[Finding] = []
    scripts = data.get("scripts", {})
    if not isinstance(scripts, dict) or not scripts:
        findings.append(_finding(cid, FAIL, "package.json has no scripts", path))
        scripts = {}
    for name, command in sorted(scripts.items()):
        if not isinstance(command, str):
            findings.append(_finding(cid, FAIL, f"script {name!r} is not a string", path))
            continue
        if re.search(r"(?<![\w-])python3(?![\w-])", command):
            findings.append(_finding(cid, FAIL, f"script {name!r} calls python3 literally ({command!r}); plain Windows has no python3 command", path))
        if re.search(r"(?:^|[;&|]\s*)bash\b", command):
            findings.append(_finding(cid, WARN, f"script {name!r} requires bash ({command!r}); offer a cross-platform command", path))
        for token in re.findall(r"[A-Za-z0-9_.*?\-/]+\.(?:py|mjs|cjs|js|json|sh|ps1|cmd|bat)\b", command):
            if token.startswith(("http", "-")):
                continue
            if "*" in token or "?" in token:
                if not _glob_matches(ctx.view, token):
                    findings.append(_finding(cid, FAIL, f"script {name!r} references {token!r} but nothing matches", path))
            elif not ctx.view.exists(token):
                findings.append(_finding(cid, FAIL, f"script {name!r} references missing file {token!r}", path))
    engines = data.get("engines", {})
    node_version = engines.get("node") if isinstance(engines, dict) else None
    if not node_version:
        findings.append(_finding(cid, WARN, "package.json engines.node is not declared", path))
    elif not re.search(r"(?:>=|\^|~)?\s*(?:1[89]|2[0-9])", str(node_version)):
        findings.append(_finding(cid, WARN, f"engines.node {node_version!r} may allow unsupported Node releases", path))
    if not data.get("license"):
        findings.append(_finding(cid, WARN, "package.json license is not declared", path))
    if data.get("type") != "module":
        findings.append(_finding(cid, WARN, "package.json type is not 'module'; the app and tests use ES modules", path))
    if not findings:
        findings.append(_finding(cid, PASS, f"package.json has {len(scripts)} scripts with resolvable targets"))
    return findings


@check("meta.desktop_build", "Desktop build configuration packages every runtime resource and target", group="metadata")
def check_desktop_build(ctx: Context) -> list[Finding]:
    cid = "meta.desktop_build"
    path = "desktop/package.json"
    if not ctx.view.exists(path):
        return [_finding(cid, FAIL, "desktop/package.json is missing", path)]
    try:
        data = json.loads(ctx.view.read_text(path))
    except Exception as exc:
        return [_finding(cid, FAIL, f"desktop/package.json is not valid JSON: {exc}", path)]
    findings: list[Finding] = []
    main = str(data.get("main") or "main.js")
    main_rel = posixpath.normpath(posixpath.join("desktop", main))
    main_text = ""
    if not ctx.view.exists(main_rel):
        findings.append(_finding(cid, FAIL, f"desktop main file {main_rel} is missing", main_rel))
    else:
        main_text = ctx.view.read_text(main_rel)
    build = data.get("build", {})
    if not isinstance(build, dict) or not build:
        # The desktop shell is the native Rust window host: check the shell
        # crates, the window host program and the platform packages that carry
        # it instead of an npm packaging configuration.
        native = [
            ("native/crates/formularly-desktop/Cargo.toml", "desktop shell crate"),
            ("native/crates/formularly-desktop/src/window.rs", "desktop window launcher"),
            ("native/crates/formularly-window/Cargo.toml", "native window host crate"),
            ("native/crates/formularly-window/src/host.rs", "native window host"),
            ("native/crates/formularly-window-ipc/src/lib.rs", "window host control channel"),
        ]
        for relative, label in native:
            if ctx.view.exists(relative):
                findings.append(_finding(cid, PASS, f"{label} is present ({relative})", relative))
            else:
                findings.append(_finding(cid, FAIL, f"{label} is missing ({relative})", relative))
        packaging = [
            "packaging/linux/install.sh",
            "packaging/linux/deb/control.in",
            "packaging/linux/appimage/AppRun",
            "packaging/macos/build_app.sh",
            "scripts/windows/build_msi.py",
        ]
        missing_packaging = [relative for relative in packaging if not ctx.view.exists(relative)]
        if missing_packaging:
            findings.append(_finding(cid, FAIL, f"desktop packaging files are missing: {', '.join(missing_packaging)}", path))
        else:
            findings.append(_finding(cid, PASS, "platform packages carry the window host"))
        window_mentions = []
        for relative in packaging:
            if ctx.view.exists(relative) and "formularly-window" in ctx.view.read_text(relative):
                window_mentions.append(relative)
        if not window_mentions:
            findings.append(_finding(cid, FAIL, "no desktop package installs formularly-window", path))
        else:
            findings.append(_finding(cid, PASS, f"desktop packages install formularly-window ({len(window_mentions)} files)"))
        return findings
    for entry in build.get("files", []) or []:
        candidate = posixpath.normpath(posixpath.join("desktop", str(entry)))
        if any(ch in str(entry) for ch in "*?["):
            if not _glob_matches(ctx.view, candidate):
                findings.append(_finding(cid, WARN, f"build.files pattern {entry!r} matches no files", path))
        elif not ctx.view.exists(candidate):
            findings.append(_finding(cid, FAIL, f"build.files entry {entry!r} does not exist ({candidate})", path))
    extra = build.get("extraResources", []) or []
    covered: set[str] = set()
    for item in extra:
        if isinstance(item, str):
            src, dst = item, item
        elif isinstance(item, dict):
            src, dst = str(item.get("from", "")), str(item.get("to", ""))
        else:
            continue
        src_rel = posixpath.normpath(posixpath.join("desktop", src)) if src else ""
        if src_rel and src_rel.startswith(".."):
            src_rel = posixpath.normpath(src_rel)
        if not src_rel or not ctx.view.exists(src_rel):
            findings.append(_finding(cid, FAIL, f"extraResources source {src!r} does not exist ({src_rel})", path))
            continue
        dest_top = dst.strip("/").split("/")[0] if dst else posixpath.basename(src_rel)
        if dest_top:
            covered.add(dest_top)
    required_resources = {"equation_editor"}
    server_rel = "equation_editor/server.py"
    if ctx.view.exists(server_rel):
        server_text = ctx.view.read_text(server_rel)
        for match in re.finditer(r"\bROOT\s*/\s*['\"]([A-Za-z0-9_.-]+)['\"]", server_text):
            name = match.group(1)
            if not name.startswith("."):
                required_resources.add(name)
        for match in re.finditer(r"APP_DIR\s*=\s*ROOT\s*/\s*['\"]([A-Za-z0-9_.-]+)['\"]", server_text):
            name = match.group(1)
            if not name.startswith("."):
                required_resources.add(name)
    else:
        findings.append(_finding(cid, WARN, "equation_editor/server.py is missing; cannot derive runtime resource directories", server_rel))
    for name in sorted(required_resources):
        if not ctx.view.is_dir(name):
            findings.append(_finding(cid, FAIL, f"server.py expects runtime directory {name}/ which is missing from the project", name))
        elif name not in covered:
            findings.append(_finding(cid, FAIL, f"extraResources omits {name}/ required at runtime by equation_editor/server.py", path))
    if required_resources and required_resources <= covered:
        findings.append(_finding(cid, PASS, f"extraResources bundles every runtime resource: {', '.join(sorted(required_resources))}"))
    linux_cfg = build.get("linux", {}) if isinstance(build.get("linux"), dict) else {}
    icon = linux_cfg.get("icon")
    if icon:
        icon_rel = posixpath.normpath(posixpath.join("desktop", str(icon)))
        if not ctx.view.exists(icon_rel):
            findings.append(_finding(cid, FAIL, f"linux icon {icon!r} does not exist ({icon_rel})", path))
        else:
            findings.append(_finding(cid, PASS, f"linux icon resolves to {icon_rel}"))
    else:
        findings.append(_finding(cid, WARN, "build.linux.icon is not set", path))
    for platform, wanted in DESKTOP_TARGETS.items():
        cfg = build.get(platform, {}) if isinstance(build.get(platform), dict) else {}
        targets = cfg.get("target", []) or []
        normalized = []
        for target in targets:
            normalized.append(str(target if isinstance(target, str) else target.get("target", "")))
        missing = [item for item in wanted if item.lower() not in [n.lower() for n in normalized if n]]
        if missing:
            findings.append(_finding(cid, WARN, f"build.{platform}.target is missing {', '.join(missing)}", path))
    for key in ("appId", "productName", "artifactName"):
        if not build.get(key):
            findings.append(_finding(cid, WARN, f"build.{key} is not set", path))
    build_json = json.dumps(build).lower()
    scheme_declared = "formularly" in json.dumps(build.get("protocols", [])).lower()
    main_has_protocol = any(token in main_text for token in ("setAsDefaultProtocolClient", "formularly://", "second-instance", "open-url", "open-file"))
    if not scheme_declared and not main_has_protocol:
        findings.append(_finding(cid, WARN, "formularly:// scheme is not declared in build.protocols and main.js has no protocol open handling", path))
    else:
        findings.append(_finding(cid, PASS, "formularly:// protocol handling is present in the desktop configuration or main process"))
    assoc_declared = "eqe" in json.dumps(build.get("fileAssociations", [])).lower()
    main_has_file_open = any(token in main_text for token in ("open-file", "second-instance", "argv", ".eqe"))
    if not assoc_declared and not main_has_file_open:
        findings.append(_finding(cid, WARN, ".eqe file association/open handling is not declared in the desktop configuration or main process", path))
    else:
        findings.append(_finding(cid, PASS, ".eqe file open handling is present in the desktop configuration or main process"))
    if main_text:
        if "process.resourcesPath" not in main_text:
            findings.append(_finding(cid, FAIL, "desktop main process does not use process.resourcesPath for packaged resources", main_rel))
        if "win32" not in main_text:
            findings.append(_finding(cid, WARN, "desktop main process does not special-case the Windows Python executable name", main_rel))
        if "windowsHide" not in main_text and "node:child_process" in main_text:
            findings.append(_finding(cid, WARN, "spawned helper processes do not set windowsHide", main_rel))
        if "requestSingleInstanceLock" not in main_text:
            findings.append(_finding(cid, WARN, "desktop main process has no single-instance lock", main_rel))
    if not findings:
        findings.append(_finding(cid, PASS, "desktop build configuration is complete"))
    return findings


# ---------------------------------------------------------------------------
# Office and integration manifests
# ---------------------------------------------------------------------------

def _first_child(element: ET.Element, name: str) -> Optional[ET.Element]:
    for child in list(element):
        if _local_name(child.tag) == name:
            return child
    return None


def _child_text(element: ET.Element, name: str) -> str:
    child = _first_child(element, name)
    if child is None:
        return ""
    text = (child.text or "").strip()
    if text:
        return text
    return (child.get("DefaultValue") or "").strip()


def _map_origin_url(url: str) -> Optional[str]:
    parts = urlsplit(url)
    path = unquote(parts.path)
    if path in ("", "/"):
        return "app/index.html"
    if path.startswith("/office/"):
        return "office/" + path[len("/office/"):].lstrip("/")
    if path.startswith("/app/"):
        return "app/" + path[len("/app/"):].lstrip("/")
    return None


def _png_size(data: bytes) -> Optional[tuple[int, int]]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


@check("meta.office_manifests", "Office add-in manifests are valid, self-consistent and reference packaged files", group="metadata")
def check_office_manifests(ctx: Context) -> list[Finding]:
    cid = "meta.office_manifests"
    findings: list[Finding] = []
    ids: dict[str, str] = {}
    origin = "https://localhost:8443"
    for rel, host_name in OFFICE_MANIFESTS:
        if not ctx.view.exists(rel):
            findings.append(_finding(cid, FAIL, f"manifest is missing: {rel}", rel))
            continue
        try:
            root = ET.fromstring(ctx.view.read_bytes(rel))
        except ET.ParseError as exc:
            findings.append(_finding(cid, FAIL, f"XML parse error: {exc}", rel))
            continue
        if _local_name(root.tag) != "OfficeApp":
            findings.append(_finding(cid, FAIL, f"root element is {_local_name(root.tag)!r}, expected OfficeApp", rel))
            continue
        namespace = root.tag.split("}", 1)[0].lstrip("{") if root.tag.startswith("{") else ""
        if namespace != "http://schemas.microsoft.com/office/appforoffice/1.1":
            findings.append(_finding(cid, WARN, f"unexpected OfficeApp namespace {namespace!r}", rel))
        manifest_id = _child_text(root, "Id")
        if not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", manifest_id):
            findings.append(_finding(cid, FAIL, f"Id {manifest_id!r} is not a GUID", rel))
        elif manifest_id.lower() in ids:
            findings.append(_finding(cid, FAIL, f"Id {manifest_id} duplicates {ids[manifest_id.lower()]}", rel))
        else:
            ids[manifest_id.lower()] = rel
        for required in ("ProviderName", "DefaultLocale", "DisplayName", "Description", "Permissions"):
            if not _child_text(root, required):
                findings.append(_finding(cid, FAIL, f"<{required}> is missing or empty", rel))
        hosts = {element.get("Name") for element in root.iter() if _local_name(element.tag) == "Host" and element.get("Name")}
        if host_name not in hosts:
            findings.append(_finding(cid, FAIL, f"Hosts must include Name={host_name!r} (found {sorted(h for h in hosts if h)})", rel))
        source_location = ""
        for element in root.iter():
            if _local_name(element.tag) == "SourceLocation" and element.get("DefaultValue"):
                source_location = element.get("DefaultValue", "")
                break
        if not source_location:
            findings.append(_finding(cid, FAIL, "DefaultSettings/SourceLocation is missing", rel))
        elif not source_location.startswith(origin + "/"):
            findings.append(_finding(cid, FAIL, f"SourceLocation {source_location!r} is not served from {origin}/", rel))
        else:
            mapped = _map_origin_url(source_location)
            if mapped is None or not ctx.view.exists(mapped):
                findings.append(_finding(cid, FAIL, f"SourceLocation {source_location!r} maps to missing file {mapped!r}", rel))
            else:
                findings.append(_finding(cid, PASS, f"SourceLocation maps to {mapped}", rel))
        domains = [element.text.strip() for element in root.iter() if _local_name(element.tag) == "AppDomain" and element.text]
        if origin not in domains:
            findings.append(_finding(cid, FAIL, f"AppDomains does not include {origin}", rel))
        for domain in domains:
            if domain.startswith("http://"):
                findings.append(_finding(cid, FAIL, f"AppDomains contains insecure origin {domain}", rel))
        for element in root.iter():
            for attr_name, value in element.attrib.items():
                if _local_attr(attr_name) != "DefaultValue":
                    continue
                if not isinstance(value, str) or not value.startswith(("http://", "https://")):
                    continue
                if value.startswith("http://"):
                    findings.append(_finding(cid, FAIL, f"insecure URL {value!r}", rel))
                    continue
                if not value.startswith(origin + "/") and not value.startswith("https://127.0.0.1:8443/"):
                    continue
                mapped = _map_origin_url(value)
                if mapped is None or not ctx.view.exists(mapped):
                    findings.append(_finding(cid, FAIL, f"URL {value!r} maps to missing file {mapped!r}", rel))
        resources = next((element for element in root.iter() if _local_name(element.tag) == "Resources"), None)
        defined_ids: set[str] = set()
        resource_images: dict[str, str] = {}
        if resources is not None:
            for element in resources.iter():
                local = _local_name(element.tag)
                if local in ("Url", "Image", "String") and element.get("id"):
                    defined_ids.add(element.get("id", ""))
                if local == "Image" and element.get("id") and element.get("DefaultValue"):
                    resource_images[element.get("id", "")] = element.get("DefaultValue", "")
        icon_files: list[tuple[str, str]] = []
        for element in root.iter():
            if _local_name(element.tag) != "Image":
                continue
            resid = element.get("resid")
            size_attr = element.get("size")
            if resid and size_attr and size_attr.isdigit() and resid in resource_images:
                mapped = _map_origin_url(resource_images[resid])
                if mapped and ctx.view.exists(mapped):
                    icon_files.append((mapped, size_attr))
        for mapped, size_attr in icon_files:
            actual = _png_size(ctx.view.read_bytes(mapped))
            if actual is None:
                findings.append(_finding(cid, FAIL, f"{mapped} is not a PNG image", mapped))
            elif actual != (int(size_attr), int(size_attr)):
                findings.append(_finding(cid, WARN, f"{mapped} is {actual[0]}x{actual[1]} but the manifest requests size={size_attr}", mapped))
        version_overrides = next((element for element in root.iter() if _local_name(element.tag) == "VersionOverrides"), None)
        if version_overrides is None:
            findings.append(_finding(cid, FAIL, "VersionOverrides is missing", rel))
        else:
            override_ns = version_overrides.tag.split("}", 1)[0].lstrip("{") if version_overrides.tag.startswith("{") else ""
            if override_ns != "http://schemas.microsoft.com/office/taskpaneappversionoverrides":
                findings.append(_finding(cid, WARN, f"VersionOverrides namespace is {override_ns!r}", rel))
            xsi_type = next((value for key, value in version_overrides.attrib.items() if _local_attr(key) == "type"), "")
            if not xsi_type.endswith("VersionOverridesV1_0"):
                findings.append(_finding(cid, WARN, f"VersionOverrides xsi:type is {xsi_type!r}", rel))
            referenced: set[str] = set()
            for element in version_overrides.iter():
                for attr_name, value in element.attrib.items():
                    if _local_attr(attr_name) == "resid":
                        referenced.add(value)
            missing_resids = sorted(referenced - defined_ids)
            if missing_resids:
                findings.append(_finding(cid, FAIL, f"VersionOverrides references undefined resid(s): {', '.join(missing_resids)}", rel))
            else:
                findings.append(_finding(cid, PASS, f"all {len(referenced)} VersionOverrides resid values are defined", rel))
        if not any(f.path == rel and f.status == FAIL for f in findings):
            findings.append(_finding(cid, PASS, f"{rel} manifest structure is valid", rel))
    return findings


def _local_refs(rel: str, text: str) -> list[str]:
    if rel.lower().endswith((".html", ".htm")):
        return HTML_REF_PATTERN.findall(text)
    refs: list[str] = []
    for pattern in JS_IMPORT_PATTERNS:
        refs.extend(pattern.findall(text))
    return refs


def _resolve_local_ref(base_rel: str, ref: str) -> Optional[str]:
    ref = ref.strip().split("#", 1)[0].split("?", 1)[0]
    if not ref or "${" in ref or ref.startswith("//"):
        return None
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", ref):
        return None
    if ref.startswith("/"):
        target = posixpath.normpath(ref.lstrip("/"))
    else:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(base_rel), ref))
    if target == ".." or target.startswith("../"):
        return "ESCAPES"
    return target


def _reference_problems(paths: Iterable[str], read_text: Callable[[str], str], restrict_prefix: str = "", limit: int = 25) -> list[tuple[str, str, str]]:
    names = set(paths)
    problems: list[tuple[str, str, str]] = []
    for rel in sorted(names):
        if not rel.endswith((".html", ".htm", ".js", ".mjs")):
            continue
        if restrict_prefix and not rel.startswith(restrict_prefix):
            continue
        try:
            text = read_text(rel)
        except Exception:
            continue
        for ref in _local_refs(rel, text):
            target = _resolve_local_ref(rel, ref)
            if target is None:
                continue
            if target == "ESCAPES":
                problems.append((rel, ref, "escapes root"))
            elif target not in names:
                problems.append((rel, ref, f"missing {target}"))
            if len(problems) >= limit:
                return problems
    return problems


@check("meta.office_assets", "Office task panes reference existing local scripts, styles and modules", group="metadata")
def check_office_assets(ctx: Context) -> list[Finding]:
    cid = "meta.office_assets"
    office_files = [f for f in ctx.view.files() if f.startswith("office/")]
    if not office_files:
        return [_finding(cid, FAIL, "office/ directory contains no files", "office")]
    problems = _reference_problems(ctx.view.files(), lambda rel: ctx.view.read_text(rel), restrict_prefix="office/")
    if not problems:
        return [_finding(cid, PASS, f"{len(office_files)} office files: every local reference resolves")]
    findings: list[Finding] = []
    for rel, ref, reason in problems[:20]:
        findings.append(_finding(cid, FAIL, f"reference {ref!r} {reason}", rel))
    if len(problems) > 20:
        findings.append(_finding(cid, FAIL, f"{len(problems) - 20} further unresolved references", "office/"))
    return findings


@check("meta.integrations", "LibreOffice and Google Docs integration packages are structurally valid", group="metadata")
def check_integrations(ctx: Context) -> list[Finding]:
    cid = "meta.integrations"
    findings: list[Finding] = []
    description = "integrations/libreoffice/description.xml"
    if ctx.view.exists(description):
        try:
            root = ET.fromstring(ctx.view.read_bytes(description))
            identifier = ""
            for element in root.iter():
                if _local_name(element.tag) == "identifier":
                    identifier = element.get("value", "")
                    break
            if not identifier:
                findings.append(_finding(cid, FAIL, "identifier value is missing", description))
            src = next((element.get("href") for element in root.iter() if _local_name(element.tag) == "src" and element.get("href")), None)
            if src and not ctx.view.exists(posixpath.join("integrations/libreoffice", src)):
                findings.append(_finding(cid, FAIL, f"extension-description src {src!r} does not exist", description))
        except ET.ParseError as exc:
            findings.append(_finding(cid, FAIL, f"XML parse error: {exc}", description))
        for rel in ("integrations/libreoffice/Addons.xcu", "integrations/libreoffice/META-INF/manifest.xml"):
            if not ctx.view.exists(rel):
                findings.append(_finding(cid, FAIL, "file is missing", rel))
                continue
            try:
                ET.fromstring(ctx.view.read_bytes(rel))
            except ET.ParseError as exc:
                findings.append(_finding(cid, FAIL, f"XML parse error: {exc}", rel))
        script = "integrations/libreoffice/Scripts/python/equation_editor_uno.py"
        if ctx.view.exists(script):
            try:
                ast.parse(ctx.view.read_text(script))
            except SyntaxError as exc:
                findings.append(_finding(cid, FAIL, f"Python syntax error: {exc}", script))
        else:
            findings.append(_finding(cid, FAIL, "LibreOffice macro script is missing", script))
    else:
        findings.append(_finding(cid, WARN, "LibreOffice extension description.xml is missing", description))
    google = "integrations/google-docs/appsscript.json"
    if ctx.view.exists(google):
        try:
            data = json.loads(ctx.view.read_text(google))
            for key in ("timeZone", "runtimeVersion", "oauthScopes"):
                if key not in data:
                    findings.append(_finding(cid, WARN, f"appsscript.json is missing {key}", google))
            if not isinstance(data.get("oauthScopes"), list) or not data.get("oauthScopes"):
                findings.append(_finding(cid, WARN, "appsscript.json oauthScopes is empty", google))
        except Exception as exc:
            findings.append(_finding(cid, FAIL, f"appsscript.json is not valid JSON: {exc}", google))
        for rel in ("integrations/google-docs/Code.gs", "integrations/google-docs/Sidebar.html"):
            if not ctx.view.exists(rel) or not ctx.view.read_bytes(rel).strip():
                findings.append(_finding(cid, FAIL, "Google Docs integration file is missing or empty", rel))
    else:
        findings.append(_finding(cid, WARN, "Google Docs appsscript.json is missing", google))
    vsto = "integrations/vsto/README.md"
    if not ctx.view.exists(vsto):
        findings.append(_finding(cid, WARN, "VSTO integration README is missing", vsto))
    if not findings:
        findings.append(_finding(cid, PASS, "LibreOffice and Google Docs integration packages are valid"))
    return findings


@check("meta.dist_packages", "Built archives in dist/ match their sources and contain no build residue", group="metadata")
def check_dist_packages(ctx: Context) -> list[Finding]:
    cid = "meta.dist_packages"
    if not ctx.view.is_dir("dist"):
        return [_finding(cid, WARN, "dist/ directory is missing; run scripts/build_dist.py")]
    findings: list[Finding] = []
    for archive_rel, spec in DIST_ARCHIVES.items():
        if not ctx.view.exists(archive_rel):
            findings.append(_finding(cid, FAIL, "distribution archive is missing; run scripts/build_dist.py", archive_rel))
            continue
        try:
            zf = zipfile.ZipFile(io.BytesIO(ctx.view.read_bytes(archive_rel)))
        except Exception as exc:
            findings.append(_finding(cid, FAIL, f"cannot open archive: {exc}", archive_rel))
            continue
        with zf:
            bad = zf.testzip()
            if bad:
                findings.append(_finding(cid, FAIL, f"corrupt entry {bad}", archive_rel))
            names = zf.namelist()
            name_set = set(names)
            residue = [n for n in names if "__pycache__" in n or n.endswith((".pyc", ".pyo", ".DS_Store"))]
            if residue:
                findings.append(_finding(cid, FAIL, f"archive contains build residue: {', '.join(residue[:5])}", archive_rel))
            kind = spec["kind"]
            archive_failed = False
            if kind == "addin":
                host = spec["host"]
                source_dir = f"office/{host}"
                expected = ["manifest.xml", "taskpane.html", "taskpane.js", "commands.html", "commands.js",
                            "assets/icon-16.png", "assets/icon-32.png", "assets/icon-64.png", "assets/icon-80.png"]
                for name in expected:
                    if name not in name_set:
                        findings.append(_finding(cid, FAIL, f"missing {name}", archive_rel))
                        archive_failed = True
                    elif zf.read(name) != ctx.view.read_bytes(f"{source_dir}/{name}"):
                        findings.append(_finding(cid, FAIL, f"{name} differs from {source_dir}/{name}; rebuild with scripts/build_dist.py", archive_rel))
                        archive_failed = True
                for shared in sorted(f for f in ctx.view.files() if f.startswith("office/shared/")):
                    target = "shared/" + shared[len("office/shared/"):]
                    if target not in name_set:
                        findings.append(_finding(cid, FAIL, f"missing shared file {target}", archive_rel))
                        archive_failed = True
                    elif zf.read(target) != ctx.view.read_bytes(shared):
                        findings.append(_finding(cid, FAIL, f"{target} differs from {shared}", archive_rel))
                        archive_failed = True
                problems = _reference_problems(name_set, lambda name: zf.read(name).decode("utf-8", "replace"), limit=200)
                escapes = sorted({(rel, ref) for rel, ref, reason in problems if reason == "escapes root"})
                # The single add-in archives use the flat side-load layout: files at
                # the root, shared/ beside them, and app/ served from the project
                # root.  Parent-relative references into app/ or shared/ are the
                # documented layout, not broken links.
                def _flat_benign(ref: str) -> bool:
                    stripped = ref
                    while stripped.startswith("../"):
                        stripped = stripped[3:]
                    return stripped.startswith("app/") or stripped.startswith("shared/")
                benign = [entry for entry in escapes if _flat_benign(entry[1])]
                escapes = [entry for entry in escapes if not _flat_benign(entry[1])]
                if benign:
                    findings.append(_finding(
                        cid, WARN,
                        f"{len(benign)} relative reference(s) use the flat side-load layout (../app or ../shared); serve app/ beside the unzipped add-in",
                        archive_rel,
                    ))
                if escapes:
                    sample = ", ".join(f"{rel} -> {ref}" for rel, ref in escapes[:4])
                    findings.append(_finding(
                        cid, FAIL,
                        f"archive layout breaks {len(escapes)} relative reference(s) that escape the archive root ({sample}); keep the office/<host>/ + office/shared/ layout or rewrite the imports",
                        archive_rel,
                    ))
                    archive_failed = True
                missing_app = sorted({ref for _rel, ref, reason in problems if reason.startswith("missing app/")})
                if missing_app:
                    findings.append(_finding(
                        cid, WARN,
                        f"archive omits {len(missing_app)} app/ module(s) imported by shared taskpane code ({', '.join(missing_app[:4])}); serve it from the project root beside app/",
                        archive_rel,
                    ))
                other_missing = sorted({(rel, ref) for rel, ref, reason in problems if reason.startswith("missing ") and not reason.startswith("missing app/")})
                if other_missing:
                    findings.append(_finding(cid, FAIL, f"unresolved references: {', '.join(f'{rel} -> {ref}' for rel, ref in other_missing[:5])}", archive_rel))
                    archive_failed = True
            elif kind == "office-all":
                for source in sorted(f for f in ctx.view.files() if f.startswith("office/")):
                    if source not in name_set:
                        findings.append(_finding(cid, FAIL, f"missing {source}", archive_rel))
                        archive_failed = True
                    elif zf.read(source) != ctx.view.read_bytes(source):
                        findings.append(_finding(cid, FAIL, f"{source} differs from the working tree; rebuild with scripts/build_dist.py", archive_rel))
                        archive_failed = True
                problems = _reference_problems(name_set, lambda name: zf.read(name).decode("utf-8", "replace"), restrict_prefix="office/", limit=200)
                missing_app = sorted({ref for _rel, ref, reason in problems if reason.startswith("missing app/")})
                if missing_app:
                    findings.append(_finding(
                        cid, WARN,
                        f"archive omits {len(missing_app)} app/ module(s) imported by office/shared code ({', '.join(missing_app[:4])}); serve it from the project root beside app/",
                        archive_rel,
                    ))
                other = sorted({(rel, ref, reason) for rel, ref, reason in problems if not reason.startswith("missing app/")})
                if other:
                    findings.append(_finding(cid, FAIL, f"unresolved references: {', '.join(f'{rel} -> {ref} ({reason})' for rel, ref, reason in other[:5])}", archive_rel))
                    archive_failed = True
            elif kind == "libreoffice":
                source_root = "integrations/libreoffice"
                source_files = [f[len(source_root) + 1:] for f in ctx.view.files() if f.startswith(source_root + "/")]
                for name in source_files:
                    if name not in name_set:
                        findings.append(_finding(cid, FAIL, f"missing {name}", archive_rel))
                        archive_failed = True
                    elif zf.read(name) != ctx.view.read_bytes(f"{source_root}/{name}"):
                        findings.append(_finding(cid, FAIL, f"{name} differs from {source_root}/{name}; rebuild with scripts/build_dist.py", archive_rel))
                        archive_failed = True
                manifest_name = "META-INF/manifest.xml"
                if manifest_name in name_set:
                    try:
                        manifest_root = ET.fromstring(zf.read(manifest_name))
                        listed = set()
                        for element in manifest_root.iter():
                            for attr_name, value in element.attrib.items():
                                if _local_attr(attr_name) == "full-path":
                                    listed.add(value)
                        unlisted = sorted(set(names) - listed - {manifest_name})
                        if unlisted:
                            findings.append(_finding(cid, WARN, f"META-INF/manifest.xml does not list: {', '.join(unlisted[:5])}", archive_rel))
                    except ET.ParseError as exc:
                        findings.append(_finding(cid, FAIL, f"META-INF/manifest.xml parse error: {exc}", archive_rel))
            if not archive_failed:
                findings.append(_finding(cid, PASS, f"{archive_rel} matches its sources ({len(names)} entries)"))
    if not any(f.status == FAIL or f.status == WARN for f in findings):
        findings.append(_finding(cid, PASS, "all distribution archives match their sources"))
    return findings


@check("meta.examples", "Sample documents and equation files are present and well formed", group="metadata")
def check_examples(ctx: Context) -> list[Finding]:
    cid = "meta.examples"
    findings: list[Finding] = []
    expected = ["examples/quadratic-formula.eqe", "examples/quadratic-formula.docx", "examples/quadratic-formula.tex",
                "examples/equation-samples.docx", "examples/equation-samples.pptx"]
    for rel in expected:
        if not ctx.view.exists(rel):
            findings.append(_finding(cid, WARN, f"example file is missing: {rel}", rel))
            continue
        data = ctx.view.read_bytes(rel)
        try:
            if rel.endswith((".docx", ".pptx")):
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    names = set(zf.namelist())
                    if "[Content_Types].xml" not in names:
                        findings.append(_finding(cid, FAIL, "not a valid Office package ([Content_Types].xml missing)", rel))
                    elif rel.endswith(".docx") and "word/document.xml" not in names:
                        findings.append(_finding(cid, FAIL, "DOCX package has no word/document.xml", rel))
                    elif rel.endswith(".pptx") and "ppt/presentation.xml" not in names:
                        findings.append(_finding(cid, FAIL, "PPTX package has no ppt/presentation.xml", rel))
            elif rel.endswith(".eqe"):
                data_obj = json.loads(data.decode("utf-8"))
                if data_obj.get("format") != "equation-editor" or not data_obj.get("latex"):
                    findings.append(_finding(cid, FAIL, "EQE file lacks format=equation-editor or latex", rel))
            elif rel.endswith(".tex") and b"$$" not in data:
                findings.append(_finding(cid, WARN, "LaTeX example has no display-math delimiters", rel))
        except Exception as exc:
            findings.append(_finding(cid, FAIL, f"malformed example: {type(exc).__name__}: {exc}", rel))
    if not any(f.status in (FAIL, WARN) for f in findings):
        findings.append(_finding(cid, PASS, f"all {len(expected)} example files are valid"))
    return findings


@check("meta.gitignore", "Repository ignore rules cover build outputs and caches", group="metadata")
def check_gitignore(ctx: Context) -> list[Finding]:
    cid = "meta.gitignore"
    path = ".gitignore"
    if not ctx.view.exists(path):
        return [_finding(cid, FAIL, ".gitignore is missing", path)]
    text = ctx.view.read_text(path)
    lines = {line.strip().rstrip("/") for line in text.splitlines() if line.strip() and not line.strip().startswith("#")}
    required = ["node_modules", ".venv", "__pycache__", ".pytest_cache", ".work", "dist/desktop", "build", "*.pyc", "*.egg-info"]
    missing = [pattern for pattern in required if pattern not in lines]
    if missing:
        return [_finding(cid, WARN, f".gitignore does not list: {', '.join(missing)}", path)]
    return [_finding(cid, PASS, f".gitignore covers {len(required)} build/cache patterns", path)]


# ---------------------------------------------------------------------------
# Runtime and entry point behaviour
# ---------------------------------------------------------------------------

@check("runtime.server_layout", "Server entry point, runtime directories and HTTPS defaults agree across files", group="runtime")
def check_runtime_server_layout(ctx: Context) -> list[Finding]:
    cid = "runtime.server_layout"
    server_rel = "equation_editor/server.py"
    main_rel = "equation_editor/__main__.py"
    if not ctx.view.exists(server_rel):
        return [_finding(cid, FAIL, "equation_editor/server.py is missing", server_rel)]
    findings: list[Finding] = []
    server_text = ctx.view.read_text(server_rel)
    referenced = set(re.findall(r"\bROOT\s*/\s*['\"]([A-Za-z0-9_.-]+)['\"]", server_text))
    for name in sorted(referenced):
        if not ctx.view.is_dir(name):
            findings.append(_finding(cid, FAIL, f"server.py serves {name}/ but the directory is missing", name))
    if referenced:
        findings.append(_finding(cid, PASS, f"server.py runtime directories exist: {', '.join(sorted(referenced))}"))
    if not any(token in server_text for token in ("load_cert_chain", "ssl.")):
        findings.append(_finding(cid, WARN, "server.py has no HTTPS support", server_rel))
    if ctx.view.exists(main_rel):
        main_text = ctx.view.read_text(main_rel)
        for flag in ("--https", "--port", "--host"):
            if flag not in main_text:
                findings.append(_finding(cid, FAIL, f"CLI option {flag} is missing from equation_editor/__main__.py", main_rel))
        if "reconfigure" in main_text:
            findings.append(_finding(cid, PASS, "CLI entry point reconfigures stdout/stderr for legacy Windows code pages", main_rel))
        else:
            findings.append(_finding(cid, WARN, "CLI entry point does not reconfigure stdout/stderr for legacy Windows code pages", main_rel))
    else:
        findings.append(_finding(cid, FAIL, "equation_editor/__main__.py is missing", main_rel))
    origin_ports: set[str] = set()
    for rel, _host in OFFICE_MANIFESTS:
        if ctx.view.exists(rel):
            text = ctx.view.read_text(rel)
            origin_ports.update(re.findall(r"https://(?:localhost|127\.0\.0\.1):(\d+)", text))
    if origin_ports:
        declared_ports: dict[str, str] = {}
        if ctx.view.exists("package.json"):
            pkg_text = ctx.view.read_text("package.json")
            for match in re.finditer(r"--https[^\"\n]*?--port\s+(\d+)", pkg_text):
                declared_ports["package.json serve:https"] = match.group(1)
            for match in re.finditer(r"--port\s+(\d+)[^\"\n]*?--https", pkg_text):
                declared_ports.setdefault("package.json serve:https", match.group(1))
        if ctx.view.exists("Makefile"):
            make_text = ctx.view.read_text("Makefile")
            https_block = re.search(r"(?ms)^https:\s*\n(.*?)(?=^\S|\Z)", make_text)
            if https_block:
                port_match = re.search(r"--port\s+(\d+)", https_block.group(1))
                if port_match:
                    declared_ports["Makefile https"] = port_match.group(1)
        if declared_ports:
            mismatched = {name: port for name, port in declared_ports.items() if port not in origin_ports}
            if mismatched:
                detail = ", ".join(f"{name} uses {port}" for name, port in sorted(mismatched.items()))
                findings.append(_finding(cid, FAIL, f"HTTPS port mismatch: manifests use {', '.join(sorted(origin_ports))} but {detail}", "office/"))
            else:
                findings.append(_finding(cid, PASS, f"HTTPS port {', '.join(sorted(origin_ports))} agrees between manifests, package.json and Makefile"))
        if ctx.view.exists(main_rel):
            main_text = ctx.view.read_text(main_rel)
            port_default = re.search(r"add_argument\(\s*['\"]--port['\"][^)]*default\s*=\s*(\d+)", main_text)
            if port_default and port_default.group(1) not in origin_ports:
                findings.append(_finding(
                    cid, WARN,
                    f"serve --https without --port uses {port_default.group(1)} while add-in manifests expect {', '.join(sorted(origin_ports))}; pass --port explicitly or align the default",
                    main_rel,
                ))
    if not findings:
        findings.append(_finding(cid, PASS, "server layout and HTTPS settings are consistent"))
    return findings


@check("runtime.cert_handling", "HTTPS certificate generation works on stock Windows and writes outside the install tree", group="runtime")
def check_runtime_cert_handling(ctx: Context) -> list[Finding]:
    cid = "runtime.cert_handling"
    server_rel = "equation_editor/server.py"
    if not ctx.view.exists(server_rel):
        return [_finding(cid, SKIP, "equation_editor/server.py is not present")]
    server_text = ctx.view.read_text(server_rel)
    helper_files = [
        rel for rel in ctx.view.files()
        if rel.endswith(".py") and rel != server_rel
        and "cert" in posixpath.basename(rel).lower()
        and "test" not in posixpath.basename(rel).lower()
    ]
    helper_text = ""
    for rel in helper_files:
        try:
            helper_text += "\n" + ctx.view.read_text(rel)
        except Exception:
            continue
    findings: list[Finding] = []
    server_openssl = bool(re.search(r"['\"]openssl['\"]", server_text))
    server_per_user = bool(re.search(r"(paths\.|LOCALAPPDATA|APPDATA|Path\.home\(\)|expanduser|platformdirs|tempfile\.gettempdir)", server_text))
    pure_python_helper = bool(re.search(r"def generate_(?:self_signed|rsa_key)|generate_rsa_key|backend[^\n]*python|cryptography", helper_text, re.I))
    helper_per_user = bool(re.search(r"(FORMULARLY_TLS_DIR|FORMULARLY_HOME|LOCALAPPDATA|Application Support|XDG_DATA_HOME)", helper_text))
    repo_relative_helper = bool(re.search(r"REPO_ROOT\s*/\s*['\"]\.[A-Za-z]", helper_text))
    if repo_relative_helper:
        findings.append(_finding(
            cid, FAIL,
            "certificate helper writes into a folder inside the installation directory; packaged installs may be read-only",
            helper_files[0],
        ))
    if server_openssl:
        if pure_python_helper:
            findings.append(_finding(
                cid, WARN,
                "server.py falls back to the openssl executable when no certificate pair exists (stock Windows has no openssl); the bundled certificate helper can generate a pair without openssl, so document or wire that path",
                server_rel,
            ))
        else:
            findings.append(_finding(
                cid, FAIL,
                "server.py calls the external openssl executable to create HTTPS certificates and no pure-Python generator is bundled; stock Windows does not ship openssl",
                server_rel,
            ))
    if server_openssl and not server_per_user:
        findings.append(_finding(cid, FAIL, "no per-user writable directory is used for generated HTTPS material", server_rel))
    if helper_files and not helper_per_user and not repo_relative_helper:
        findings.append(_finding(
            cid, WARN,
            f"certificate helper {helper_files[0]} does not resolve a per-user certificate folder; align the helper output with the server location",
            helper_files[0],
        ))
    if not findings:
        findings.append(_finding(cid, PASS, "HTTPS certificate handling stores material in a per-user directory and needs no external tool on stock Windows"))
    return findings


def _python_packaging_files(ctx: Context) -> list[str]:
    out: list[str] = []
    for rel in ctx.view.files():
        if not rel.endswith(".py"):
            continue
        parts = rel.split("/")
        if len(parts) > 1 and parts[0] in ("app", "tests", "equation_editor", "integrations"):
            continue
        out.append(rel)
    return out


def _is_install_surface(rel: str) -> bool:
    base = posixpath.basename(rel).lower()
    parts = rel.split("/")
    if parts[0] in ("packaging", "installer", "installers"):
        return True
    return bool(re.match(r"^(install|uninstall|setup|launch|start|bootstrap|audit|formularly)", base))


def _call_name(node: ast.Call) -> tuple[str, Optional[str]]:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id, None
    if isinstance(func, ast.Attribute):
        receiver = func.value.id if isinstance(func.value, ast.Name) else None
        return func.attr, receiver
    return "", None


def _const_str(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


@check("runtime.python_portability", "Packaging Python scripts are syntax-clean and UTF-8/Windows safe", group="runtime")
def check_runtime_python_portability(ctx: Context) -> list[Finding]:
    cid = "runtime.python_portability"
    files = _python_packaging_files(ctx)
    if not files:
        return [_finding(cid, SKIP, "no packaging Python scripts found")]
    findings: list[Finding] = []
    total_issues = 0
    for rel in files:
        try:
            source = ctx.view.read_text(rel)
            tree = ast.parse(source, filename=rel)
        except SyntaxError as exc:
            findings.append(_finding(cid, FAIL, f"Python syntax error on line {exc.lineno}: {exc.msg}", rel))
            total_issues += 1
            continue
        strict = _is_install_surface(rel)
        encoding_status = FAIL if strict else WARN
        issues: list[tuple[int, str, str]] = []
        has_reconfigure = "reconfigure" in source
        non_ascii_prints: list[int] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name, receiver = _call_name(node)
                keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                if name == "open" and (receiver in (None, "io", "codecs")):
                    mode = _const_str(node.args[1]) if len(node.args) > 1 else None
                    mode_kw = _const_str(keywords.get("mode")) if keywords.get("mode") is not None else None
                    mode = mode or mode_kw or "r"
                    if "b" not in mode and "encoding" not in keywords:
                        issues.append((node.lineno, encoding_status, "open() for text without encoding='utf-8'"))
                if name in ("read_text", "write_text") and "encoding" not in keywords and isinstance(node.func, ast.Attribute):
                    receiver = node.func.value
                    wrapper_names = {"view", "snap", "snapshot", "tree"}
                    wrapper = isinstance(receiver, ast.Attribute) and receiver.attr in wrapper_names
                    wrapper = wrapper or (isinstance(receiver, ast.Name) and (receiver.id in wrapper_names or receiver.id.endswith(("view", "snap", "tree"))))
                    if not wrapper:
                        issues.append((node.lineno, encoding_status, f"{name}() without encoding='utf-8'"))
                if name in ("run", "call", "check_call", "check_output", "Popen") and receiver in ("subprocess", None):
                    if "shell" in keywords and isinstance(keywords["shell"], ast.Constant) and keywords["shell"].value is True:
                        issues.append((node.lineno, WARN, "subprocess call uses shell=True"))
                    if "text" in keywords and isinstance(keywords["text"], ast.Constant) and keywords["text"].value is True and "encoding" not in keywords:
                        issues.append((node.lineno, encoding_status, "subprocess text=True without encoding='utf-8'"))
                    if node.args and isinstance(node.args[0], (ast.List, ast.Tuple)):
                        first = _const_str(node.args[0].elts[0]) if node.args[0].elts else None
                        if first == "python3":
                            issues.append((node.lineno, FAIL, "spawns literal 'python3'; use sys.executable"))
                        elif first == "python":
                            issues.append((node.lineno, WARN, "spawns literal 'python'; use sys.executable from the active environment"))
                if name in ("system", "popen") and receiver == "os":
                    issues.append((node.lineno, WARN, f"os.{name}() bypasses shell quoting rules"))
                if name == "print":
                    for arg in node.args:
                        text = _const_str(arg)
                        if text and any(ord(ch) > 127 for ch in text):
                            non_ascii_prints.append(node.lineno)
                if name == "write" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Attribute):
                    pass
            if isinstance(node, ast.Attribute) and node.attr == "write" and isinstance(node.value, ast.Attribute):
                attr_name = node.value.attr
                if attr_name in ("stdout", "stderr"):
                    pass
        if non_ascii_prints and not has_reconfigure:
            issues.append((min(non_ascii_prints), WARN, "prints non-ASCII text without reconfiguring stdout/stderr error handling"))
        seen_lines: set[tuple[int, str]] = set()
        unique = []
        for lineno, status, message in issues:
            key = (lineno, message)
            if key in seen_lines:
                continue
            seen_lines.add(key)
            unique.append((lineno, status, message))
        if not unique:
            findings.append(_finding(cid, PASS, f"{rel}: parses cleanly; UTF-8 and process invocation are safe", rel))
        for lineno, status, message in unique:
            findings.append(_finding(cid, status, f"line {lineno}: {message}", rel))
            total_issues += 1
    if total_issues == 0:
        findings.append(_finding(cid, PASS, f"{len(files)} packaging Python files passed portability checks"))
    return findings


# ---------------------------------------------------------------------------
# Platform scripts
# ---------------------------------------------------------------------------

_PS_HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.S)


def _strip_ps_comments(text: str) -> str:
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    text = _PS_HERE_STRING.sub("''", text)
    out_lines: list[str] = []
    for line in text.splitlines():
        quote: Optional[str] = None
        index = 0
        buf: list[str] = []
        while index < len(line):
            ch = line[index]
            if quote:
                buf.append(ch)
                if ch == quote:
                    if quote == "'" and index + 1 < len(line) and line[index + 1] == "'":
                        buf.append(line[index + 1])
                        index += 2
                        continue
                    quote = None
                elif quote == '"' and ch == "`" and index + 1 < len(line):
                    buf.append(line[index + 1])
                    index += 2
                    continue
            else:
                if ch in ('"', "'"):
                    quote = ch
                    buf.append(ch)
                elif ch == "#":
                    break
                else:
                    buf.append(ch)
            index += 1
        out_lines.append("".join(buf))
    return "\n".join(out_lines)


def _strip_quoted(code: str) -> str:
    code = _PS_HERE_STRING.sub("''", code)
    out: list[str] = []
    quote: Optional[str] = None
    index = 0
    while index < len(code):
        ch = code[index]
        if quote:
            if ch == quote:
                if index + 1 < len(code) and code[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            elif ch == "`":
                index += 2
                continue
        else:
            if ch in ('"', "'"):
                quote = ch
            else:
                out.append(ch)
        index += 1
    return "".join(out)


def _brace_balance(code: str) -> int:
    cleaned = _strip_quoted(code)
    return cleaned.count("{") - cleaned.count("}")


@check("scripts.powershell", "PowerShell scripts are per-user, encoding-safe and free of hard-coded python3", group="scripts")
def check_powershell(ctx: Context) -> list[Finding]:
    cid = "scripts.powershell"
    files = [f for f in ctx.view.files() if f.lower().endswith((".ps1", ".psm1"))]
    if not files:
        return [_finding(cid, SKIP, "no PowerShell scripts found")]
    findings: list[Finding] = []
    for rel in files:
        data = ctx.view.read_bytes(rel)
        text = data.decode("utf-8-sig", "replace")
        code = _strip_ps_comments(text)
        issues: list[tuple[str, str]] = []
        bom = data.startswith(b"\xef\xbb\xbf")
        if any(byte >= 128 for byte in data) and not bom:
            issues.append((FAIL, "non-ASCII text without a UTF-8 BOM; Windows PowerShell 5.1 reads it as ANSI"))
        if re.search(r"#Requires\s+-RunAsAdministrator", text, re.I):
            issues.append((FAIL, "requires administrator rights"))
        hklm_lines = [line for line in code.splitlines() if re.search(r"(?:HKLM:|HKEY_LOCAL_MACHINE\b)", line, re.I)]
        if hklm_lines:
            if any(re.search(r"(New-Item|Set-Item|New-ItemProperty|Set-ItemProperty|Remove-Item|reg\s+add)", line, re.I) for line in hklm_lines):
                issues.append((FAIL, "writes to HKLM/HKEY_LOCAL_MACHINE; per-user installs must stay under HKCU"))
            else:
                issues.append((WARN, "reads HKLM/HKEY_LOCAL_MACHINE; prefer HKCU checks"))
        if re.search(r"\[\s*Environment\s*\]::SetEnvironmentVariable\([^)]*['\"]Machine['\"]", code, re.I):
            issues.append((FAIL, "sets a machine-wide environment variable; use the User scope"))
        if re.search(r"Set-ExecutionPolicy[^\n]*LocalMachine", code, re.I):
            issues.append((FAIL, "changes machine-wide PowerShell execution policy"))
        unquoted = _strip_quoted(code)
        for line in unquoted.splitlines():
            if not re.search(r"(?<![\w-])python3(?![\w-])", line):
                continue
            if re.search(r"\b(Get-Command|where(?:\.exe)?|Test-Path|foreach)\b", line, re.I):
                continue
            issues.append((FAIL, "calls python3; detect py -3 / python or use the virtual environment interpreter"))
            break
        if not re.search(r"\$ErrorActionPreference\s*=\s*['\"]Stop['\"]", code, re.I):
            issues.append((WARN, "$ErrorActionPreference = 'Stop' is not set"))
        if re.search(r"Invoke-WebRequest[^\n]*?http://", code, re.I):
            issues.append((FAIL, "downloads over http://"))
        if re.search(r"\b(?:Invoke-Expression|iex)\b", code, re.I):
            issues.append((WARN, "uses Invoke-Expression; avoid evaluating downloaded text"))
        balance = _brace_balance(code)
        if balance != 0:
            issues.append((WARN, f"unbalanced braces in script body (difference {balance:+d})"))
        if not issues:
            findings.append(_finding(cid, PASS, f"{rel}: PowerShell checks passed", rel))
        for status, message in issues:
            findings.append(_finding(cid, status, message, rel))
    if not findings:
        findings.append(_finding(cid, PASS, f"{len(files)} PowerShell scripts passed static checks"))
    return findings


@check("scripts.windows_installer", "Windows MSI generator, signing hook and script installers are consistent", group="scripts")
def check_windows_installer(ctx: Context) -> list[Finding]:
    cid = "scripts.windows_installer"
    required = [
        "scripts/windows/build_installer.ps1",
        "scripts/windows/build_msi.py",
        "scripts/windows/msi_format.py",
        "scripts/windows/sign_installer.ps1",
        "scripts/windows/install.ps1",
        "scripts/windows/uninstall.ps1",
        "scripts/windows/verify.ps1",
        "scripts/windows/common.ps1",
        "scripts/windows/check-ole.ps1",
    ]
    missing = [rel for rel in required if not ctx.view.exists(rel)]
    if missing:
        return [_finding(cid, FAIL, "missing Windows installer file(s): " + ", ".join(missing), missing[0])]
    findings: list[Finding] = []
    build_installer = ctx.view.read_text("scripts/windows/build_installer.ps1")
    build_msi = ctx.view.read_text("scripts/windows/build_msi.py")
    sign_installer = ctx.view.read_text("scripts/windows/sign_installer.ps1")
    common = ctx.view.read_text("scripts/windows/common.ps1")
    install = ctx.view.read_text("scripts/windows/install.ps1")
    uninstall = ctx.view.read_text("scripts/windows/uninstall.ps1")
    if "build_msi.py" not in build_installer or "sign_installer.ps1" not in build_installer:
        findings.append(_finding(cid, FAIL, "build_installer.ps1 does not call the MSI generator and signing hook", "scripts/windows/build_installer.ps1"))
    if "msi_format" not in build_msi or "ProductCode" not in build_msi or "UpgradeCode" not in build_msi:
        findings.append(_finding(cid, FAIL, "build_msi.py does not use the MSI format helper or product/upgrade codes", "scripts/windows/build_msi.py"))
    msi_format = ctx.view.read_text("scripts/windows/msi_format.py")
    for needle in ("packageCode", "Registry", "Shortcut", "CustomAction", "InstallExecuteSequence"):
        if needle not in build_msi and needle not in msi_format:
            findings.append(_finding(cid, FAIL, f"MSI generator does not emit {needle}", "scripts/windows/build_msi.py"))
    if "signtool.exe" not in sign_installer or "No code-signing certificate" not in sign_installer:
        findings.append(_finding(cid, FAIL, "sign_installer.ps1 lacks the signtool hook or the missing-certificate refusal", "scripts/windows/sign_installer.ps1"))
    if "[Microsoft.Win32.RegistryKey]::OpenBaseKey" not in common or ".DeleteSubKeyTree(" not in common:
        findings.append(_finding(cid, FAIL, "common.ps1 does not write and remove registry keys through the .NET registry API", "scripts/windows/common.ps1"))
    if "Write-Error" in install or "Write-Error" in uninstall:
        findings.append(_finding(cid, FAIL, "installer scripts still route errors through Write-Error", "scripts/windows/install.ps1"))
    if "check-ole.ps1" not in common:
        findings.append(_finding(cid, FAIL, "the installation plan does not install check-ole.ps1", "scripts/windows/common.ps1"))
    if "KeepData" not in uninstall or "RemoveData" not in uninstall:
        findings.append(_finding(cid, FAIL, "uninstall.ps1 lacks the local-data keep/remove options", "scripts/windows/uninstall.ps1"))
    if not findings:
        findings.append(_finding(cid, PASS, "Windows MSI generator, signing hook, registry API helpers and script installers are consistent"))
    return findings


@check("scripts.batch", "Batch wrappers use CRLF, quote their directory and never call python3", group="scripts")
def check_batch(ctx: Context) -> list[Finding]:
    cid = "scripts.batch"
    files = [f for f in ctx.view.files() if f.lower().endswith((".cmd", ".bat"))]
    if not files:
        return [_finding(cid, SKIP, "no batch files found")]
    findings: list[Finding] = []
    for rel in files:
        data = ctx.view.read_bytes(rel)
        text = data.decode("utf-8", "replace")
        issues: list[tuple[str, str]] = []
        has_crlf = b"\r\n" in data
        has_lone_lf = re.search(rb"(?<!\r)\n", data) is not None
        if has_lone_lf and not has_crlf:
            issues.append((WARN, "LF-only line endings; cmd.exe labels and goto expect CRLF"))
        elif has_lone_lf and has_crlf:
            issues.append((WARN, "mixed LF and CRLF line endings"))
        if any(byte >= 128 for byte in data) and not re.search(r"\bchcp\s+65001\b", text, re.I):
            issues.append((WARN, "non-ASCII text without chcp 65001"))
        if not re.search(r"\bsetlocal\b", text, re.I):
            issues.append((WARN, "setlocal is not used"))
        for line in text.splitlines():
            candidate = re.sub(r'\bset\s+"[^"]*"', "", line, flags=re.I)
            if not re.search(r"(?<![\w-])python3(?![\w-])", candidate):
                continue
            if re.search(r"(?:>\s*nul|where(?:\.exe)?\s+python3|-c\s+\"import sys)", candidate, re.I):
                continue
            issues.append((FAIL, "calls python3; use py -3 or python"))
            break
        uses_dp0 = "%~dp0" in text
        uses_quoted_dp0 = bool(re.search(r'"[^"]*%~dp0[^"]*"', text))
        if not re.search(r'(?:cd\s+/d|pushd)\s+"?%~dp0', text, re.I) and not (uses_dp0 and uses_quoted_dp0):
            issues.append((WARN, 'does not switch to its own directory with cd /d "%~dp0" or pushd "%~dp0"'))
        for number, line in enumerate(text.splitlines(), 1):
            if "%~dp0" in line and not re.search(r'"[^"]*%~dp0[^"]*"', line) and not line.strip().lower().startswith(("rem ", "::")):
                issues.append((WARN, f"line {number}: %~dp0 is not inside quotes"))
        if re.search(r"\bpowershell(?:\.exe)?\b", text, re.I) and not re.search(r"-ExecutionPolicy\s+Bypass", text, re.I):
            issues.append((WARN, "invokes PowerShell without -ExecutionPolicy Bypass"))
        if not issues:
            findings.append(_finding(cid, PASS, f"{rel}: batch checks passed", rel))
        for status, message in issues:
            findings.append(_finding(cid, status, message, rel))
    if not findings:
        findings.append(_finding(cid, PASS, f"{len(files)} batch files passed static checks"))
    return findings


@check("scripts.shell", "Shell scripts are LF-only, syntactically valid and fail fast", group="scripts")
def check_shell(ctx: Context) -> list[Finding]:
    cid = "scripts.shell"
    files = [f for f in ctx.view.files() if f.lower().endswith((".sh", ".command"))]
    if not files:
        return [_finding(cid, SKIP, "no shell scripts found")]
    findings: list[Finding] = []
    for rel in files:
        data = ctx.view.read_bytes(rel)
        text = data.decode("utf-8", "replace")
        issues: list[tuple[str, str]] = []
        if b"\r" in data:
            issues.append((FAIL, "contains carriage returns (CRLF); POSIX shells need LF line endings"))
        first_line = text.splitlines()[0] if text.splitlines() else ""
        is_library = bool(re.search(r"(?:^|[_-])(common|lib|libs|helpers?|utils?)\.sh$", posixpath.basename(rel), re.I))
        if not is_library:
            if not first_line.startswith("#!"):
                issues.append((WARN, "missing shebang line"))
            elif "bash" not in first_line and re.search(r"(\[\[(?!:)|\bpipefail\b|\bfunction\b)", text):
                issues.append((WARN, "uses bash syntax but the shebang is not bash"))
            if not rel.lower().endswith(".command") and not re.search(r"\bset\s+-[a-zA-Z]*[eu]", text):
                issues.append((WARN, "does not use set -e / set -u for fail-fast behaviour"))
        if rel.lower().endswith(".command") and "dirname" not in text:
            issues.append((WARN, ".command file does not locate its own directory with dirname"))
        local = ctx.view.local_path(rel)
        if ctx.tools.get("bash") and local is not None:
            proc = subprocess.run([ctx.tools["bash"], "-n", str(local)], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip().splitlines()
                issues.append((FAIL, f"bash -n failed: {detail[0] if detail else 'syntax error'}"))
        else:
            findings.append(_finding(cid, SKIP, "bash -n skipped (archive input or bash unavailable)", rel))
        if not issues:
            findings.append(_finding(cid, PASS, f"{rel}: shell checks passed", rel))
        for status, message in issues:
            findings.append(_finding(cid, status, message, rel))
    if not findings:
        findings.append(_finding(cid, PASS, f"{len(files)} shell scripts passed static checks"))
    return findings


@check("scripts.desktop_files", "Desktop entries and shared MIME definitions agree and validate", group="scripts")
def check_desktop_files(ctx: Context) -> list[Finding]:
    cid = "scripts.desktop_files"
    findings: list[Finding] = []
    mime_defs: dict[str, list[str]] = {}
    for rel in ctx.view.files():
        if not rel.lower().endswith(".xml"):
            continue
        try:
            data = ctx.view.read_bytes(rel)
        except Exception:
            continue
        if b"shared-mime-info" not in data and not (b"<mime-type" in data and b"<glob" in data):
            continue
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            findings.append(_finding(cid, FAIL, f"XML parse error: {exc}", rel))
            continue
        if _local_name(root.tag) != "mime-info":
            continue
        namespace = root.tag.split("}", 1)[0].lstrip("{") if root.tag.startswith("{") else ""
        if namespace != "http://www.freedesktop.org/standards/shared-mime-info":
            findings.append(_finding(cid, WARN, f"unexpected shared-mime-info namespace {namespace!r}", rel))
        for element in root:
            if _local_name(element.tag) != "mime-type":
                continue
            mime_type = element.get("type") or ""
            globs = [g.get("pattern") for g in element if _local_name(g.tag) == "glob" and g.get("pattern")]
            if not mime_type:
                findings.append(_finding(cid, FAIL, "mime-type element has no type attribute", rel))
                continue
            if not globs and not any(_local_name(child.tag) == "magic" for child in element):
                findings.append(_finding(cid, WARN, f"{mime_type} defines no glob or magic pattern", rel))
            if not any(_local_name(child.tag) == "comment" for child in element):
                findings.append(_finding(cid, WARN, f"{mime_type} has no comment element", rel))
            mime_defs.setdefault(mime_type, []).extend(globs or [])
    eqe_types = sorted(t for t, globs in mime_defs.items() if any(fnmatch.fnmatchcase("example.eqe", g) for g in globs))
    if mime_defs:
        if not eqe_types:
            findings.append(_finding(cid, FAIL, "no shared-mime-info mime-type defines a glob matching *.eqe"))
        else:
            findings.append(_finding(cid, PASS, f"*.eqe is registered as {', '.join(eqe_types)}"))
    desktops = [f for f in ctx.view.files() if f.lower().endswith(".desktop")]
    if not desktops:
        findings.append(_finding(cid, SKIP, "no .desktop files found"))
        return findings
    for rel in desktops:
        text = ctx.view.read_text(rel)
        if "\r" in text:
            findings.append(_finding(cid, WARN, "CRLF line endings; desktop entries should use LF", rel))
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str  # type: ignore[assignment]
        try:
            parser.read_string(text)
        except configparser.Error as exc:
            findings.append(_finding(cid, FAIL, f"cannot parse desktop entry: {exc}", rel))
            continue
        if "Desktop Entry" not in parser:
            findings.append(_finding(cid, FAIL, "missing [Desktop Entry] group", rel))
            continue
        entry = parser["Desktop Entry"]
        for key in ("Type", "Name", "Exec"):
            if not entry.get(key):
                findings.append(_finding(cid, FAIL, f"missing {key}= value", rel))
        if entry.get("Type") and entry.get("Type") != "Application":
            findings.append(_finding(cid, FAIL, f"Type is {entry.get('Type')!r}, expected Application", rel))
        icon = entry.get("Icon", "")
        if not icon:
            findings.append(_finding(cid, WARN, "Icon= is not set", rel))
        elif "/" in icon and not icon.startswith(("/usr/", "/opt/", "/snap/")):
            candidate = icon.lstrip("/")
            if not (ctx.view.exists(candidate) or ctx.view.exists(posixpath.normpath(posixpath.join(posixpath.dirname(rel), icon)))):
                findings.append(_finding(cid, WARN, f"Icon {icon!r} does not resolve inside the project", rel))
        mimes = [item for item in (entry.get("MimeType") or "").split(";") if item]
        if "x-scheme-handler/formularly" not in mimes:
            findings.append(_finding(cid, FAIL, "MimeType does not include x-scheme-handler/formularly", rel))
        for mime_type in eqe_types:
            if mime_type not in mimes:
                findings.append(_finding(cid, FAIL, f"MimeType does not include {mime_type} for .eqe documents", rel))
        exec_line = entry.get("Exec", "")
        if "x-scheme-handler/formularly" in mimes and not re.search(r"%[uU]", exec_line):
            findings.append(_finding(cid, FAIL, "Exec handles formularly:// URLs but has no %u/%U placeholder", rel))
        tokens = exec_line.split()
        if tokens:
            first = tokens[0].strip('"')
            if "/" in first and not first.startswith(("/usr/", "/opt/", "/bin/", "/snap/")):
                candidate = first.lstrip("/") if first.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(rel), first))
                if not (ctx.view.exists(candidate) or ctx.view.exists(first.lstrip("/"))):
                    findings.append(_finding(cid, FAIL, f"Exec target {first!r} does not exist in the project", rel))
        categories = [item for item in (entry.get("Categories") or "").split(";") if item]
        if categories and not any(item in ("Education", "Science", "Office", "Graphics", "Utility") for item in categories):
            findings.append(_finding(cid, WARN, f"Categories {categories} has no Education/Science/Office/Graphics category", rel))
        local = ctx.view.local_path(rel)
        if ctx.tools.get("desktop-file-validate") and local is not None:
            proc = subprocess.run([ctx.tools["desktop-file-validate"], str(local)], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                detail = (proc.stdout or proc.stderr).strip().splitlines()
                findings.append(_finding(cid, WARN, f"desktop-file-validate: {detail[0] if detail else 'reported issues'}", rel))
    if not any(f.status in (FAIL, WARN) for f in findings):
        findings.append(_finding(cid, PASS, f"{len(desktops)} desktop entries and {len(mime_defs)} MIME types are valid"))
    return findings


@check("scripts.macos_bundle", "macOS app bundles declare the formularly:// scheme, .eqe documents and executable", group="scripts")
def check_macos_bundle(ctx: Context) -> list[Finding]:
    cid = "scripts.macos_bundle"
    plists = [f for f in ctx.view.files() if f.lower().endswith("info.plist")
              or (f.lower().endswith(".plist") and f.startswith(("packaging/", "macos/", "desktop/")))]
    if not plists:
        return [_finding(cid, SKIP, "no macOS property lists or app bundles found")]
    findings: list[Finding] = []
    for rel in plists:
        try:
            info = plistlib.loads(ctx.view.read_bytes(rel))
        except Exception as exc:
            findings.append(_finding(cid, FAIL, f"property list parse error: {exc}", rel))
            continue
        if not isinstance(info, dict):
            findings.append(_finding(cid, FAIL, "property list root is not a dictionary", rel))
            continue
        if "CFBundleIdentifier" not in info and "Label" not in info:
            findings.append(_finding(cid, WARN, "property list has neither CFBundleIdentifier nor Label", rel))
            continue
        if "CFBundleIdentifier" in info:
            for key in ("CFBundleName", "CFBundleExecutable", "CFBundlePackageType", "CFBundleShortVersionString", "CFBundleVersion"):
                if key not in info:
                    findings.append(_finding(cid, FAIL, f"{key} is missing", rel))
            version = str(info.get("CFBundleShortVersionString", ""))
            if version and version != ctx.target:
                findings.append(_finding(cid, FAIL, f"CFBundleShortVersionString is {version}, expected {ctx.target}", rel))
            url_types = info.get("CFBundleURLTypes") or []
            schemes: list[str] = []
            for item in url_types:
                if isinstance(item, dict):
                    schemes.extend(str(s) for s in (item.get("CFBundleURLSchemes") or []))
            if "formularly" not in [s.lower() for s in schemes]:
                findings.append(_finding(cid, FAIL, "CFBundleURLTypes does not register the formularly URL scheme", rel))
            document_types = info.get("CFBundleDocumentTypes") or []
            extensions: list[str] = []
            for item in document_types:
                if isinstance(item, dict):
                    extensions.extend(str(e).lower().lstrip(".") for e in (item.get("CFBundleTypeExtensions") or []))
                    extensions.extend(str(u).lower() for u in (item.get("LSItemContentTypes") or []))
            if not any(ext == "eqe" or ext.endswith(".eqe") or "eqe" in ext for ext in extensions):
                findings.append(_finding(cid, FAIL, "CFBundleDocumentTypes does not declare the .eqe extension", rel))
            if "NSHighResolutionCapable" not in info:
                findings.append(_finding(cid, WARN, "NSHighResolutionCapable is not set", rel))
            if "LSMinimumSystemVersion" not in info:
                findings.append(_finding(cid, WARN, "LSMinimumSystemVersion is not set", rel))
            if rel.endswith(".app/Contents/Info.plist"):
                app_root = rel[: -len("Contents/Info.plist")]
                executable = str(info.get("CFBundleExecutable", ""))
                executable_rel = f"{app_root}Contents/MacOS/{executable}"
                if not ctx.view.exists(executable_rel):
                    findings.append(_finding(cid, FAIL, f"CFBundleExecutable {executable!r} is missing at {executable_rel}", rel))
                elif ctx.view.snap.kind == "dir" and os.name != "nt":
                    mode = ctx.view.mode(executable_rel) or 0
                    if not mode & 0o111:
                        findings.append(_finding(cid, WARN, f"{executable_rel} is not marked executable", executable_rel))
                icon = info.get("CFBundleIconFile")
                if icon:
                    icon_name = str(icon)
                    candidates = [f"{app_root}Contents/Resources/{icon_name}", f"{app_root}Contents/Resources/{icon_name}.icns"]
                    if not any(ctx.view.exists(candidate) for candidate in candidates):
                        findings.append(_finding(cid, WARN, f"CFBundleIconFile {icon_name!r} is missing under Contents/Resources", rel))
    if not any(f.status in (FAIL, WARN) for f in findings):
        findings.append(_finding(cid, PASS, f"{len(plists)} macOS property lists are valid"))
    return findings


@check("scripts.pyinstaller", "PyInstaller specs reference existing entry scripts, data files and icons", group="scripts")
def check_pyinstaller(ctx: Context) -> list[Finding]:
    cid = "scripts.pyinstaller"
    specs = [f for f in ctx.view.files() if f.lower().endswith(".spec")]
    if not specs:
        return [_finding(cid, SKIP, "no PyInstaller spec files found")]
    findings: list[Finding] = []
    for rel in specs:
        try:
            tree = ast.parse(ctx.view.read_text(rel), filename=rel)
        except SyntaxError as exc:
            findings.append(_finding(cid, FAIL, f"spec syntax error on line {exc.lineno}: {exc.msg}", rel))
            continue
        analyses = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and _call_name(node)[0] == "Analysis"]
        if not analyses:
            findings.append(_finding(cid, WARN, "spec does not call Analysis()", rel))
            continue
        problems = 0
        for call in analyses:
            keywords = {kw.arg: kw.value for kw in call.keywords if kw.arg}
            scripts = call.args[0] if call.args else keywords.get("scripts")
            if isinstance(scripts, (ast.List, ast.Tuple)):
                for element in scripts.elts:
                    value = _const_str(element)
                    if value is None:
                        continue
                    candidates = [value, posixpath.normpath(posixpath.join(posixpath.dirname(rel), value))]
                    if not any(ctx.view.exists(candidate) for candidate in candidates):
                        findings.append(_finding(cid, FAIL, f"Analysis entry script {value!r} does not exist", rel))
                        problems += 1
            datas = keywords.get("datas")
            if isinstance(datas, (ast.List, ast.Tuple)):
                for element in datas.elts:
                    if not isinstance(element, (ast.Tuple, ast.List)) or not element.elts:
                        continue
                    source = _const_str(element.elts[0])
                    if source is None:
                        continue
                    base = source.split("*", 1)[0].rstrip("/")
                    candidates = [base, posixpath.normpath(posixpath.join(posixpath.dirname(rel), base))]
                    if "*" in source:
                        matched = any(fnmatch.fnmatch(rel_path, source) or fnmatch.fnmatch(rel_path, posixpath.join(posixpath.dirname(rel), source)) for rel_path in ctx.view.files())
                        if not matched:
                            findings.append(_finding(cid, WARN, f"datas pattern {source!r} matches no files", rel))
                            problems += 1
                    elif not any(ctx.view.exists(candidate) for candidate in candidates):
                        findings.append(_finding(cid, FAIL, f"datas source {source!r} does not exist", rel))
                        problems += 1
            icon = keywords.get("icon")
            icon_value = _const_str(icon) if icon is not None else None
            if icon_value:
                candidates = [icon_value, posixpath.normpath(posixpath.join(posixpath.dirname(rel), icon_value))]
                if not any(ctx.view.exists(candidate) for candidate in candidates):
                    findings.append(_finding(cid, FAIL, f"icon {icon_value!r} does not exist", rel))
                    problems += 1
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _call_name(node)[0] in ("EXE", "COLLECT"):
                for kw in node.keywords:
                    if kw.arg == "name":
                        value = _const_str(kw.value)
                        if value and "formularly" not in value.lower():
                            findings.append(_finding(cid, WARN, f"bundle name {value!r} does not mention Formularly", rel))
        if problems == 0:
            findings.append(_finding(cid, PASS, f"{rel}: spec inputs exist", rel))
    if not findings:
        findings.append(_finding(cid, PASS, f"{len(specs)} PyInstaller specs passed static checks"))
    return findings


@check("scripts.javascript", "Packaging JavaScript files parse with the active Node.js runtime", group="scripts")
def check_javascript(ctx: Context) -> list[Finding]:
    cid = "scripts.javascript"
    files = []
    for rel in ctx.view.files():
        if not rel.endswith((".js", ".mjs", ".cjs")):
            continue
        if rel.startswith(("app/", "tests/", "integrations/")):
            continue
        if rel.startswith(("desktop/", "packaging/", "scripts/")) or "/" not in rel:
            files.append(rel)
    if not files:
        return [_finding(cid, SKIP, "no packaging JavaScript files found")]
    node = ctx.tools.get("node")
    if not node:
        return [_finding(cid, SKIP, "node is not on PATH; JavaScript syntax check skipped")]
    findings: list[Finding] = []
    for rel in files:
        local = ctx.view.local_path(rel)
        if local is None:
            findings.append(_finding(cid, SKIP, "node --check skipped for archive input", rel))
            continue
        proc = subprocess.run([node, "--check", str(local)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            findings.append(_finding(cid, FAIL, f"node --check failed: {detail[0] if detail else 'syntax error'}", rel))
        else:
            findings.append(_finding(cid, PASS, f"{rel}: syntax is valid", rel))
    if not findings:
        findings.append(_finding(cid, PASS, f"{len(files)} JavaScript files passed node --check"))
    return findings


@check("scripts.workflows", "CI workflow files are valid and reference existing scripts", group="scripts")
def check_workflows(ctx: Context) -> list[Finding]:
    cid = "scripts.workflows"
    workflows = [f for f in ctx.view.files() if f.startswith(".github/workflows/") and f.lower().endswith((".yml", ".yaml"))]
    if not workflows:
        return [_finding(cid, SKIP, "no workflow files found")]
    findings: list[Finding] = []
    for rel in workflows:
        text = ctx.view.read_text(rel)
        problems = 0
        if any(line.startswith("\t") or "\t" in line[: len(line) - len(line.lstrip())] for line in text.splitlines() if line.strip()):
            findings.append(_finding(cid, FAIL, "YAML indentation contains tab characters", rel))
            problems += 1
        if _yaml is not None:
            try:
                _yaml.safe_load(text)
            except Exception as exc:
                findings.append(_finding(cid, FAIL, f"YAML parse error: {exc}", rel))
                problems += 1
        lower = text.lower()
        for name in ("windows", "macos", "ubuntu"):
            if name not in lower:
                findings.append(_finding(cid, WARN, f"matrix does not mention {name}", rel))
                problems += 1
        for action in ("actions/checkout", "actions/setup-python"):
            if action not in text:
                findings.append(_finding(cid, WARN, f"workflow does not use {action}", rel))
                problems += 1
        if re.search(r"PYTHONUTF8|PYTHONIOENCODING", text):
            findings.append(_finding(cid, WARN, "workflow sets PYTHONUTF8/PYTHONIOENCODING; suites should pass in a plain environment", rel))
            problems += 1
        for match in re.finditer(r"(?:python3?|py|bash|sh|pwsh|powershell)\s+(?:-[A-Za-z]+\s+)*([A-Za-z0-9_./\\-]+\.(?:py|sh|ps1))", text):
            token = match.group(1).replace("\\", "/")
            if any(marker in token for marker in ("${{", "%", "$", "<", ">")):
                continue
            if not ctx.view.exists(token) and not any(fnmatch.fnmatch(rel_path, token) for rel_path in ctx.view.files()):
                findings.append(_finding(cid, FAIL, f"workflow invokes {token!r} which does not exist", rel))
                problems += 1
        for match in re.finditer(r"\bnode\s+(?:--test\s+)?([A-Za-z0-9_./\\-]+\.(?:mjs|js))", text):
            token = match.group(1).replace("\\", "/")
            if any(marker in token for marker in ("${{", "%", "$")):
                continue
            if "*" in token:
                if not _glob_matches(ctx.view, token):
                    findings.append(_finding(cid, FAIL, f"workflow references {token!r} which matches nothing", rel))
                    problems += 1
            elif not ctx.view.exists(token):
                findings.append(_finding(cid, FAIL, f"workflow references {token!r} which does not exist", rel))
                problems += 1
        if ctx.options.previous_version and ctx.options.previous_version != ctx.target and ctx.options.previous_version in text:
            findings.append(_finding(cid, WARN, f"workflow still mentions {ctx.options.previous_version}", rel))
            problems += 1
        if problems == 0:
            findings.append(_finding(cid, PASS, f"{rel}: workflow is valid and references existing files", rel))
    if not findings:
        findings.append(_finding(cid, PASS, f"{len(workflows)} workflow files passed static checks"))
    return findings


# ---------------------------------------------------------------------------
# Release archive checks
# ---------------------------------------------------------------------------

@check("delivery.layout", "Release archive has the expected top-level layout", group="delivery", delivery_only=True)
def check_delivery_layout(ctx: Context) -> list[Finding]:
    cid = "delivery.layout"
    findings: list[Finding] = []
    top_files = sorted(p for p, e in ctx.snap.entries.items() if not e.is_dir and "/" not in p)
    top_dirs = sorted(p for p, e in ctx.snap.entries.items() if e.is_dir and "/" not in p)
    changes = [p for p in top_files if _is_changes_name(p)]
    if ctx.prefix:
        project_dir = ctx.prefix.rstrip("/")
        if changes:
            findings.append(_finding(cid, PASS, f"release root contains {changes[0]} next to {project_dir}/", changes[0]))
        else:
            findings.append(_finding(cid, FAIL, f"CHANGES-{ctx.target}.md must sit at the archive root next to {project_dir}/"))
        extra_dirs = [d for d in top_dirs if d != project_dir]
        if extra_dirs:
            findings.append(_finding(cid, FAIL, f"unexpected top-level director(y/ies): {', '.join(extra_dirs)}"))
        else:
            findings.append(_finding(cid, PASS, f"single project folder {project_dir}/ at the archive root", project_dir))
        extra_files = [f for f in top_files if f not in changes]
        if extra_files:
            findings.append(_finding(cid, WARN, f"unexpected top-level file(s): {', '.join(extra_files[:5])}"))
    else:
        if changes:
            findings.append(_finding(cid, PASS, f"release root contains {changes[0]}", changes[0]))
        else:
            findings.append(_finding(cid, FAIL, f"release root has no CHANGES-{ctx.target}.md"))
    if not ctx.view.exists("package.json"):
        findings.append(_finding(cid, FAIL, "project root is missing package.json", "package.json"))
    elif ctx.view.exists("Cargo.toml"):
        findings.append(_finding(cid, PASS, "project root contains Cargo.toml and package.json"))
    elif ctx.view.exists("pyproject.toml"):
        findings.append(_finding(cid, PASS, "project root contains pyproject.toml and package.json"))
    else:
        findings.append(_finding(cid, FAIL, "project root is missing Cargo.toml", "Cargo.toml"))
    return findings


def _changelog_candidates(ctx: Context) -> list[tuple[str, str]]:
    """Return (label, raw_or_relative_path) pairs for changelog files."""
    out: list[tuple[str, str]] = []
    if ctx.prefix:
        for path in sorted(ctx.snap.files()):
            if "/" not in path and _is_changes_name(path):
                out.append((path, path))
    else:
        for rel in ctx.view.files():
            if "/" not in rel and _is_changes_name(rel):
                out.append((rel, rel))
    return out


@check("delivery.changelog", "Changelog is present and complete", group="delivery", delivery_only=True)
def check_delivery_changelog(ctx: Context) -> list[Finding]:
    cid = "delivery.changelog"
    candidates = _changelog_candidates(ctx)
    if not candidates:
        return [_finding(cid, FAIL, f"CHANGES-{ctx.target}.md is missing from the release")]
    label, path = next(((l, p) for l, p in candidates if l == f"CHANGES-{ctx.target}.md"), candidates[0])
    if ctx.prefix:
        text = ctx.snap.read_text(path)
    else:
        text = ctx.view.read_text(path)
    findings: list[Finding] = []
    if len(text.strip()) < 200:
        findings.append(_finding(cid, FAIL, "changelog is nearly empty", label))
    lower = text.lower()
    for word in ("windows", "macos", "linux", "web", "word", "powerpoint"):
        if word not in lower:
            findings.append(_finding(cid, WARN, f"changelog does not mention {word}", label))
    if not any(f.status == FAIL for f in findings):
        findings.append(_finding(cid, PASS, f"{label} is complete ({len(text.split())} words)"))
    return findings


@check("delivery.required_files", "Release contains the required project files and packages", group="delivery", delivery_only=True)
def check_delivery_required(ctx: Context) -> list[Finding]:
    cid = "delivery.required_files"
    findings: list[Finding] = []
    missing_core = [rel for rel in DELIVERY_REQUIRED if not ctx.view.exists(rel)]
    for rel in missing_core:
        findings.append(_finding(cid, FAIL, f"required file is missing: {rel}", rel))
    if not missing_core:
        findings.append(_finding(cid, PASS, f"all {len(DELIVERY_REQUIRED)} required files are present"))
    for rel in DELIVERY_EXPECTED:
        if not ctx.view.exists(rel):
            findings.append(_finding(cid, WARN, f"expected file is missing: {rel}", rel))
    return findings


@check("delivery.forbidden", "Release contains no caches, scratch folders, stray source folders or build residue", group="delivery", delivery_only=True)
def check_delivery_forbidden(ctx: Context) -> list[Finding]:
    cid = "delivery.forbidden"
    groups: dict[str, list[str]] = {}
    for path, entry in sorted(ctx.snap.entries.items()):
        rel = path[len(ctx.prefix):] if ctx.prefix and path.startswith(ctx.prefix) else path
        parts = rel.split("/")
        reason = None
        if rel == "dist/desktop" or rel.startswith("dist/desktop/"):
            reason = "desktop build output"
        elif any(part in FORBIDDEN_SEGMENTS for part in parts):
            bad = next(part for part in parts if part in FORBIDDEN_SEGMENTS)
            if bad in (".git", ".hg", ".svn"):
                reason = "version-control folder"
            else:
                reason = "cache or virtual environment directory"
        elif any(part.endswith(".egg-info") for part in parts):
            reason = "egg-info build metadata"
        elif any(
            part.startswith(".") and part not in HIDDEN_WALK_ALLOW and (index < len(parts) - 1 or entry.is_dir)
            for index, part in enumerate(parts)
            if part not in (".", "..")
        ):
            reason = "hidden tool directory"
        elif entry.is_dir:
            continue
        elif posixpath.splitext(rel)[1].lower() in FORBIDDEN_SUFFIXES:
            reason = "compiled or editor residue"
        elif posixpath.basename(rel) in FORBIDDEN_NAMES:
            reason = "OS metadata file"
        if reason:
            groups.setdefault(reason, []).append(path + ("/" if entry.is_dir else ""))
    if not groups:
        return [_finding(cid, PASS, "no caches, scratch folders, stray source folders or build residue found")]
    findings: list[Finding] = []
    for reason, paths in sorted(groups.items()):
        sample = ", ".join(paths[:5])
        more = f" (+{len(paths) - 5} more)" if len(paths) > 5 else ""
        findings.append(_finding(cid, FAIL, f"{reason}: {len(paths)} item(s): {sample}{more}"))
    return findings


@check("delivery.zip_integrity", "Zip archive is structurally sound and safe to extract on every platform", group="delivery", delivery_only=True)
def check_delivery_zip_integrity(ctx: Context) -> list[Finding]:
    cid = "delivery.zip_integrity"
    snap = ctx.snap
    if snap.kind != "zip":
        return [_finding(cid, SKIP, "input is a directory, not a zip archive")]
    findings: list[Finding] = []
    if snap.crc_bad:
        findings.append(_finding(cid, FAIL, f"CRC check failed for: {', '.join(snap.crc_bad[:5])}"))
    if snap.duplicates:
        findings.append(_finding(cid, FAIL, f"duplicate entries: {', '.join(sorted(set(snap.duplicates))[:5])}"))
    if snap.encrypted:
        findings.append(_finding(cid, FAIL, f"encrypted entries cannot be audited: {', '.join(snap.encrypted[:5])}"))
    if not snap.files():
        findings.append(_finding(cid, FAIL, "archive contains no files"))
    absolute = [n for n in snap.raw_names if n.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", n)]
    traversal = [n for n in snap.raw_names if ".." in n.replace("\\", "/").split("/")]
    backslash = [n for n in snap.raw_names if "\\" in n]
    if absolute:
        findings.append(_finding(cid, FAIL, f"absolute entry paths: {', '.join(absolute[:5])}"))
    if traversal:
        findings.append(_finding(cid, FAIL, f"path traversal entries: {', '.join(traversal[:5])}"))
    if backslash:
        findings.append(_finding(cid, WARN, f"entries use backslash separators: {', '.join(backslash[:5])}"))
    links = [p for p, e in snap.entries.items() if e.is_symlink and not e.is_dir]
    for link in links:
        try:
            target = snap.read_bytes(link).decode("utf-8", "replace").strip()
        except Exception:
            target = ""
        if not target or target.startswith(("/", "..")):
            findings.append(_finding(cid, FAIL, f"symlink {link} points outside the archive ({target!r})", link))
        else:
            findings.append(_finding(cid, WARN, f"archive contains symlink {link} -> {target}", link))
    by_case: dict[str, list[str]] = {}
    for path in snap.entries:
        by_case.setdefault(path.lower(), []).append(path)
    collisions = sorted(sorted(group) for group in by_case.values() if len(group) > 1)
    for group in collisions[:10]:
        findings.append(_finding(cid, FAIL, f"case-insensitive name collision: {' / '.join(group)}"))
    if not any(f.status in (FAIL, WARN) for f in findings):
        findings.append(_finding(
            cid, PASS,
            f"zip archive is healthy: {len(snap.files())} files, {snap.uncompressed_total / 1_000_000:.1f} MB uncompressed, {snap.compressed_total / 1_000_000:.1f} MB compressed",
        ))
    return findings


@check("delivery.permissions", "Shell launchers keep executable permission bits in the release", group="delivery", delivery_only=True)
def check_delivery_permissions(ctx: Context) -> list[Finding]:
    cid = "delivery.permissions"
    scripts: list[str] = []
    for rel in ctx.view.files():
        lower = rel.lower()
        if lower.endswith((".sh", ".command")) or "/contents/macos/" in lower:
            scripts.append(rel)
        elif "." not in posixpath.basename(rel):
            try:
                head = ctx.view.read_bytes(rel)[:2]
            except Exception:
                head = b""
            if head == b"#!":
                scripts.append(rel)
    if not scripts:
        return [_finding(cid, SKIP, "no shell launchers found")]
    findings: list[Finding] = []
    zip_mode = ctx.snap.kind == "zip"
    zero_mode: list[str] = []
    not_exec: list[str] = []
    for rel in scripts:
        mode = ctx.view.mode(rel)
        if mode is None:
            continue
        if zip_mode and mode == 0:
            zero_mode.append(rel)
        elif not mode & 0o111:
            not_exec.append(rel)
    if zero_mode:
        findings.append(_finding(cid, WARN, f"archive stores no Unix mode bits; chmod +x needed after extraction for: {', '.join(zero_mode[:5])}"))
    if not_exec:
        status = FAIL if zip_mode else WARN
        findings.append(_finding(cid, status, f"not executable: {', '.join(not_exec[:8])}"))
    if not zero_mode and not not_exec:
        findings.append(_finding(cid, PASS, f"{len(scripts)} shell launchers are executable"))
    return findings


@check("delivery.encoding", "Every text file in the release is valid UTF-8", group="delivery", delivery_only=True)
def check_delivery_encoding(ctx: Context) -> list[Finding]:
    cid = "delivery.encoding"
    findings: list[Finding] = []
    checked = 0
    bom_warn: list[str] = []
    for rel in ctx.view.files():
        if _is_binary_path(rel):
            continue
        ext = posixpath.splitext(rel)[1].lower()
        try:
            data = ctx.view.read_bytes(rel)
        except Exception as exc:
            findings.append(_finding(cid, FAIL, f"cannot read file: {exc}", rel))
            continue
        if b"\x00" in data[:8192] and ext not in (".json", ".xml", ".plist", ".xcu"):
            continue
        checked += 1
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            findings.append(_finding(cid, FAIL, f"not valid UTF-8 at byte {exc.start}", rel))
            continue
        if data.startswith(b"\xef\xbb\xbf") and ext in (".json", ".xml", ".xcu", ".plist", ".toml", ".js", ".mjs", ".html", ".css"):
            bom_warn.append(rel)
    for rel in bom_warn[:10]:
        findings.append(_finding(cid, WARN, "UTF-8 BOM may confuse JSON/XML parsers", rel))
    if not any(f.status == FAIL for f in findings):
        findings.append(_finding(cid, PASS, f"{checked} text files decode as UTF-8"))
    return findings


def _format_mb(size: int) -> str:
    return f"{size / 1_000_000:.2f} MB"


def _collect_artifacts(ctx: Context) -> tuple[list[tuple[str, Path]], list[str]]:
    found: list[tuple[str, Path]] = []
    missing: list[str] = []
    for value in ctx.options.artifacts:
        candidate = Path(value)
        if not candidate.is_absolute():
            if ctx.snap.kind == "dir" and (Path(ctx.snap.label) / candidate).exists():
                candidate = Path(ctx.snap.label) / candidate
            else:
                candidate = Path.cwd() / candidate
        if not candidate.exists():
            missing.append(value)
            continue
        if candidate.is_dir():
            for child in sorted(candidate.rglob("*")):
                if child.is_file():
                    found.append((f"{value}/{child.relative_to(candidate).as_posix()}", child))
        else:
            found.append((value, candidate))
    if not found and ctx.snap.kind == "dir":
        root = Path(ctx.snap.label)
        for rel in ctx.view.files():
            if rel.startswith("dist/desktop/"):
                candidate = root / ctx.view.prefix / rel
                if candidate.is_file():
                    found.append((rel, candidate))
    return found, missing


def _read_ar_entries(data: bytes) -> Optional[list[tuple[str, bytes]]]:
    if not data.startswith(b"!<arch>\n"):
        return None
    entries: list[tuple[str, bytes]] = []
    position = 8
    while position + 60 <= len(data):
        header = data[position:position + 60]
        name = header[:16].decode("ascii", "replace").strip().rstrip("/")
        size_text = header[48:58].decode("ascii", "replace").strip()
        try:
            size = int(size_text)
        except ValueError:
            break
        start = position + 60
        entries.append((name, data[start:start + size]))
        position = start + size + (size % 2)
    return entries


def _tar_entry_bytes(payload: bytes, suffix: str, wanted: str) -> Optional[bytes]:
    try:
        if suffix.endswith(".gz"):
            raw = gzip.decompress(payload)
        elif suffix.endswith(".xz") or suffix.endswith(".lzma"):
            raw = lzma.decompress(payload)
        elif suffix.endswith(".zst"):
            return None
        else:
            raw = payload
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            for entry in archive.getmembers():
                if entry.isfile() and posixpath.basename(entry.name) == wanted:
                    handle = archive.extractfile(entry)
                    return handle.read() if handle is not None else None
    except Exception:
        return None
    return None


def _tar_names(payload: bytes, suffix: str) -> Optional[list[str]]:
    try:
        if suffix.endswith(".gz"):
            raw = gzip.decompress(payload)
        elif suffix.endswith(".xz") or suffix.endswith(".lzma"):
            raw = lzma.decompress(payload)
        elif suffix.endswith(".zst"):
            return None
        else:
            raw = payload
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            return archive.getnames()
    except Exception:
        return None


def _residue_entries(names: Iterable[str]) -> list[str]:
    residue = []
    for name in names:
        parts = name.replace("\\", "/").split("/")
        hidden = any(
            part.startswith(".") and part not in (".", "..") and part not in HIDDEN_WALK_ALLOW
            for part in parts[:-1]
        )
        if hidden or any(part in FORBIDDEN_SEGMENTS for part in parts) or name.endswith((".pyc", ".pyo", ".DS_Store")):
            residue.append(name)
    return residue


def _artifact_version_from_name(name: str) -> Optional[str]:
    match = re.search(r"(?<!\d)(\d+\.\d+\.\d+\.\d+)(?!\d)", name)
    return match.group(1) if match else None


@check("artifacts.format", "Built artifacts have the expected container format and version metadata", group="delivery")
def check_artifact_formats(ctx: Context) -> list[Finding]:
    cid = "artifacts.format"
    found, missing = _collect_artifacts(ctx)
    findings: list[Finding] = []
    for value in missing:
        findings.append(_finding(cid, FAIL, f"artifact not found: {value}", value))
    if not found and not missing:
        return [_finding(cid, SKIP, "no built artifacts supplied; pass --artifact PATH to inspect installers and bundles")]
    for label, path in found:
        name = path.name
        lower = name.lower()
        version = _artifact_version_from_name(name)
        if version and version != ctx.target:
            findings.append(_finding(cid, FAIL, f"artifact filename carries version {version}, expected {ctx.target}", label))
        try:
            data = path.read_bytes()
        except Exception as exc:
            findings.append(_finding(cid, FAIL, f"cannot read artifact: {exc}", label))
            continue
        if lower.endswith((".zip", ".whl")):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    bad = zf.testzip()
                    if bad:
                        findings.append(_finding(cid, FAIL, f"corrupt zip entry {bad}", label))
                        continue
                    names = zf.namelist()
                    unsafe = [n for n in names if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/")]
                    if unsafe:
                        findings.append(_finding(cid, FAIL, f"unsafe entries: {', '.join(unsafe[:4])}", label))
                        continue
                    if lower.endswith(".whl"):
                        metadata_name = next((n for n in names if n.endswith(".dist-info/METADATA")), None)
                        if metadata_name is None:
                            findings.append(_finding(cid, FAIL, "wheel has no .dist-info/METADATA", label))
                            continue
                        metadata = zf.read(metadata_name).decode("utf-8", "replace")
                        version_match = re.search(r"(?m)^Version:\s*(\S+)", metadata)
                        wheel_version = version_match.group(1) if version_match else ""
                        if wheel_version != ctx.target:
                            findings.append(_finding(cid, FAIL, f"wheel Metadata Version is {wheel_version!r}, expected {ctx.target}", label))
                        else:
                            findings.append(_finding(cid, PASS, f"wheel {metadata_name} declares Version {wheel_version}", label))
                    else:
                        findings.append(_finding(cid, PASS, f"zip archive is healthy ({len(names)} entries)", label))
                        for plist_name in [n for n in names if n.endswith("Contents/Info.plist")]:
                            try:
                                info = plistlib.loads(zf.read(plist_name))
                            except Exception as exc:
                                findings.append(_finding(cid, FAIL, f"{plist_name} is not a valid property list: {exc}", label))
                                continue
                            bundle_version = str(info.get("CFBundleShortVersionString", ""))
                            if bundle_version != ctx.target:
                                findings.append(_finding(cid, FAIL, f"{plist_name} CFBundleShortVersionString is {bundle_version!r}, expected {ctx.target}", label))
                            schemes = []
                            for item in info.get("CFBundleURLTypes") or []:
                                if isinstance(item, dict):
                                    schemes.extend(str(scheme).lower() for scheme in (item.get("CFBundleURLSchemes") or []))
                            extensions = []
                            for item in info.get("CFBundleDocumentTypes") or []:
                                if isinstance(item, dict):
                                    extensions.extend(str(ext).lower().lstrip(".") for ext in (item.get("CFBundleTypeExtensions") or []))
                            if "formularly" not in schemes:
                                findings.append(_finding(cid, WARN, f"{plist_name} does not register the formularly URL scheme", label))
                            if "eqe" not in extensions:
                                findings.append(_finding(cid, WARN, f"{plist_name} does not declare the .eqe document type", label))
                            if bundle_version == ctx.target and "formularly" in schemes and "eqe" in extensions:
                                findings.append(_finding(cid, PASS, f"{plist_name} declares version {bundle_version}, formularly:// and .eqe", label))
            except Exception as exc:
                findings.append(_finding(cid, FAIL, f"invalid zip archive: {exc}", label))
        elif lower.endswith(".deb"):
            entries = _read_ar_entries(data)
            if entries is None:
                findings.append(_finding(cid, FAIL, "not an ar archive (missing !<arch> header)", label))
                continue
            names = {entry_name for entry_name, _payload in entries}
            control_entry = next(((entry_name, payload) for entry_name, payload in entries if entry_name.startswith("control.tar")), None)
            if control_entry is None:
                findings.append(_finding(cid, FAIL, "deb has no control.tar entry", label))
                continue
            suffix = control_entry[0][len("control.tar"):]
            control_bytes = _tar_entry_bytes(control_entry[1], suffix, "control")
            if control_bytes is None:
                findings.append(_finding(cid, SKIP, f"cannot decompress control.tar{suffix} with the standard library", label))
                continue
            control_text = control_bytes.decode("utf-8", "replace")
            fields = dict(re.findall(r"(?m)^([A-Za-z-]+):\s*(.*)$", control_text))
            deb_version = fields.get("Version", "")
            package = fields.get("Package", "")
            architecture = fields.get("Architecture", "")
            if deb_version != ctx.target:
                findings.append(_finding(cid, FAIL, f"deb control Version is {deb_version!r}, expected {ctx.target}", label))
            if not package:
                findings.append(_finding(cid, FAIL, "deb control has no Package field", label))
            if not any(name.startswith("data.tar") for name in names):
                findings.append(_finding(cid, FAIL, "deb has no data.tar entry", label))
            data_entry = next(((entry_name, payload) for entry_name, payload in entries if entry_name.startswith("data.tar")), None)
            payload_names: Optional[list[str]] = None
            if data_entry is not None:
                payload_names = _tar_names(data_entry[1], data_entry[0][len("data.tar"):])
                if payload_names is None:
                    findings.append(_finding(cid, SKIP, f"cannot decompress {data_entry[0]} with the standard library", label))
                else:
                    residue = _residue_entries(payload_names)
                    if residue:
                        findings.append(_finding(cid, FAIL, f"deb payload contains cache/build residue: {', '.join(residue[:5])}", label))
                    joined = " ".join(payload_names)
                    for expected in ("usr/lib/formularly/formularly", "usr/lib/formularly/app/index.html"):
                        if expected not in joined:
                            findings.append(_finding(cid, WARN, f"deb payload does not contain {expected}", label))
            if deb_version == ctx.target and package and payload_names is not None:
                findings.append(_finding(cid, PASS, f"deb {package} {deb_version} ({architecture or 'unknown arch'}) is well formed ({len(payload_names)} payload entries)", label))
        elif lower.endswith(".appimage"):
            if data[:4] != b"\x7fELF":
                findings.append(_finding(cid, FAIL, "AppImage does not start with an ELF header", label))
            else:
                appimage_type = data[8:11] == b"AI\x02"
                if os.name != "nt":
                    mode = path.stat().st_mode & 0o777
                    if mode & 0o111 == 0:
                        findings.append(_finding(cid, WARN, "AppImage is not executable (chmod +x needed)", label))
                findings.append(_finding(cid, PASS, f"ELF AppImage{' type 2' if appimage_type else ''} ({_format_mb(len(data))})", label))
        elif lower.endswith((".exe", ".msi")):
            if lower.endswith(".msi"):
                ok = data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
                kind = "MSI compound file"
            else:
                ok = data[:2] == b"MZ"
                kind = "PE executable"
            findings.append(_finding(cid, PASS if ok else FAIL, f"{kind} header {'present' if ok else 'missing'}", label))
        elif lower.endswith(".dmg"):
            ok = len(data) > 512 and data[-512:-508] == b"koly"
            findings.append(_finding(cid, PASS if ok else FAIL, f"DMG trailer {'present' if ok else 'missing'}", label))
        elif lower.endswith((".tar.gz", ".tgz")):
            try:
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
                    entries = archive.getmembers()
                    unsafe = [m.name for m in entries if m.name.startswith("/") or ".." in m.name.split("/")]
                    names = [m.name for m in entries]
                    residue = _residue_entries(names)
                    if unsafe:
                        findings.append(_finding(cid, FAIL, f"unsafe tar entries: {', '.join(unsafe[:4])}", label))
                    elif residue:
                        findings.append(_finding(cid, FAIL, f"tar.gz contains cache/build residue: {', '.join(residue[:5])}", label))
                    else:
                        findings.append(_finding(cid, PASS, f"tar.gz archive is healthy ({len(entries)} entries)", label))
            except Exception as exc:
                findings.append(_finding(cid, FAIL, f"invalid tar.gz archive: {exc}", label))
        else:
            if data[:4] == b"\x7fELF":
                if os.name != "nt":
                    mode = path.stat().st_mode & 0o777
                    if mode & 0o111 == 0:
                        findings.append(_finding(cid, WARN, "executable is not marked executable (chmod +x needed)", label))
                findings.append(_finding(cid, PASS, f"ELF executable ({_format_mb(len(data))})", label))
            elif data[:2] == b"MZ":
                findings.append(_finding(cid, PASS, f"PE executable ({_format_mb(len(data))})", label))
            elif data[:2] == b"#!":
                findings.append(_finding(cid, PASS, "script launcher", label))
            else:
                findings.append(_finding(cid, WARN, f"unrecognised artifact type for {name}; size checked only", label))
    return findings


@check("delivery.size", "Release size is reported and desktop artifacts stay under the size target", group="delivery", delivery_only=True)
def check_delivery_size(ctx: Context) -> list[Finding]:
    cid = "delivery.size"
    findings: list[Finding] = []
    project_files = ctx.view.files()
    total = sum(ctx.snap.entries[ctx.view.prefix + rel].size for rel in project_files if ctx.view.prefix + rel in ctx.snap.entries)
    count = len(project_files)
    extra = ""
    if ctx.snap.kind == "zip":
        extra = f", {_format_mb(ctx.snap.compressed_total)} compressed"
    findings.append(_finding(cid, PASS, f"release holds {count} project files, {_format_mb(total)} uncompressed{extra}"))
    limit_bytes = int(ctx.options.max_artifact_mb * 1_000_000)
    artifacts, _missing = _collect_artifacts(ctx)
    if not artifacts:
        findings.append(_finding(cid, SKIP, f"no desktop artifacts supplied; pass --artifact PATH to check the {ctx.options.max_artifact_mb:g} MB target"))
        return findings
    for label, path in artifacts:
        try:
            size = path.stat().st_size
        except OSError as exc:
            findings.append(_finding(cid, FAIL, f"cannot stat artifact: {exc}", label))
            continue
        if size > limit_bytes:
            findings.append(_finding(cid, FAIL, f"artifact is {_format_mb(size)}, above the {ctx.options.max_artifact_mb:g} MB target", label))
        else:
            findings.append(_finding(cid, PASS, f"artifact is {_format_mb(size)} (target {ctx.options.max_artifact_mb:g} MB)", label))
    return findings
    for label, size in artifacts:
        if size > limit_bytes:
            findings.append(_finding(cid, FAIL, f"artifact is {_format_mb(size)}, above the {ctx.options.max_artifact_mb:g} MB target", label))
        else:
            findings.append(_finding(cid, PASS, f"artifact is {_format_mb(size)} (target {ctx.options.max_artifact_mb:g} MB)", label))
    return findings


@check("delivery.path_leaks", "Release text files contain no developer-specific absolute paths", group="delivery", delivery_only=True)
def check_delivery_path_leaks(ctx: Context) -> list[Finding]:
    cid = "delivery.path_leaks"
    patterns = [
        (re.compile(r"/workspace/[A-Za-z0-9_.-]+"), "workspace path"),
        (re.compile(r"/home/([A-Za-z0-9._-]+)/"), "home directory path"),
        (re.compile(r"/Users/([A-Za-z0-9._-]+)/"), "macOS home directory path"),
        (re.compile(r"[A-Za-z]:\\Users\\([^\\\s\"']+)\\"), "Windows user directory path"),
    ]
    allowed = {"you", "yourname", "user", "username", "example", "<user>", "<name>", "%username%", "public", "default"}
    findings: list[Finding] = []
    for rel in ctx.view.files():
        if rel.startswith("tests/"):
            continue
        if not _is_text_path(rel) and posixpath.splitext(rel)[1]:
            continue
        try:
            text = ctx.view.read_text(rel, errors="replace")
        except Exception:
            continue
        for pattern, label in patterns:
            for match in pattern.finditer(text):
                if match.groups():
                    name = match.group(1).lower().strip("<>")
                    if name in allowed or name.startswith("%"):
                        continue
                findings.append(_finding(cid, WARN, f"{label}: {match.group(0)!r}", rel))
                break
    if not findings:
        return [_finding(cid, PASS, "no developer-specific absolute paths found")]
    return findings[:30]


# ---------------------------------------------------------------------------
# Reporting and command line
# ---------------------------------------------------------------------------

def summarize(findings: Sequence[Finding]) -> dict[str, int | str]:
    counts: dict[str, int | str] = {PASS: 0, FAIL: 0, WARN: 0, SKIP: 0, "total": 0}
    for finding in findings:
        counts[finding.status] = int(counts.get(finding.status, 0)) + 1
        counts["total"] = int(counts["total"]) + 1
    return counts


def format_text(findings: Sequence[Finding], ctx: Context, verbose: bool = False) -> str:
    lines = [
        "Formularly packaging audit",
        f"Source: {ctx.source_label}",
        f"Layout: {ctx.layout}",
        f"Target version: {ctx.target}",
        "",
    ]
    shown = [f for f in findings if verbose or f.status != PASS]
    if shown:
        for finding in shown:
            suffix = f" [{finding.path}]" if finding.path else ""
            lines.append(f"{finding.status:<4} {finding.check}: {finding.message}{suffix}")
    else:
        lines.append("All checks passed.")
    counts = summarize(findings)
    lines.append("")
    lines.append(
        f"Checks: {counts['total']} | Passed: {counts[PASS]} | Failed: {counts[FAIL]} | "
        f"Warnings: {counts[WARN]} | Skipped: {counts[SKIP]}"
    )
    lines.append(f"Result: {'FAIL' if counts[FAIL] else 'PASS'}")
    return "\n".join(lines) + "\n"


def _md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def format_markdown(findings: Sequence[Finding], ctx: Context, verbose: bool = False) -> str:
    counts = summarize(findings)
    lines = [
        "# Formularly packaging audit",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Source | `{_md_cell(ctx.source_label)}` |",
        f"| Layout | {ctx.layout} |",
        f"| Target version | {ctx.target} |",
        f"| Result | {'FAIL' if counts[FAIL] else 'PASS'} |",
        "",
        "## Summary",
        "",
        "| Checks | Passed | Failed | Warnings | Skipped |",
        "| --- | --- | --- | --- | --- |",
        f"| {counts['total']} | {counts[PASS]} | {counts[FAIL]} | {counts[WARN]} | {counts[SKIP]} |",
        "",
        "## Findings",
        "",
        "| Status | Check | Detail | Path |",
        "| --- | --- | --- | --- |",
    ]
    shown = [f for f in findings if verbose or f.status != PASS]
    for finding in shown:
        lines.append(
            f"| {finding.status} | `{finding.check}` | {_md_cell(finding.message)} | {_md_cell(finding.path)} |"
        )
    hidden = len(findings) - len(shown)
    if hidden:
        lines.append("")
        lines.append(f"{hidden} passed check(s) hidden; pass `--verbose` to list them.")
    if not shown:
        lines.append("")
        lines.append("All checks passed.")
    return "\n".join(lines) + "\n"


def run_checks(ctx: Context, only: Optional[Sequence[str]] = None) -> list[Finding]:
    prefixes = [item for item in (only if only is not None else ctx.options.only) if item]
    findings: list[Finding] = []
    for chk in REGISTRY:
        if prefixes and not any(chk.id == p or chk.id.startswith(p.rstrip(".") + ".") for p in prefixes):
            continue
        if chk.delivery_only and ctx.layout != "delivery":
            findings.append(Finding(chk.id, SKIP, "release archive checks run with --delivery"))
            continue
        try:
            result = chk.fn(ctx)
            items = list(result) if result is not None else []
        except Exception as exc:  # noqa: BLE001 - a broken check must be visible in the report
            items = [Finding(chk.id, FAIL, f"check raised {type(exc).__name__}: {exc}")]
        if not items:
            items = [Finding(chk.id, PASS, "ok")]
        findings.extend(items)
    return findings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audit_packaging.py",
        description="Audit Formularly packaging outputs, metadata and release archives.",
    )
    parser.add_argument("--root", default=None, help="source checkout, extracted release directory or release zip")
    parser.add_argument("--archive", default=None, help="release zip archive (alternative to --root)")
    parser.add_argument("--target-version", default=DEFAULT_TARGET_VERSION, help=f"release version to require (default {DEFAULT_TARGET_VERSION})")
    parser.add_argument("--previous-version", default=DEFAULT_PREVIOUS_VERSION, help="previous version to search for; pass an empty string to disable")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--delivery", action="store_true", help="treat the input as a release archive or extracted release")
    layout.add_argument("--repo", action="store_true", help="treat the input as a source checkout")
    parser.add_argument("--strict", action="store_true", help="treat warnings as failures")
    parser.add_argument("--format", choices=("text", "json", "markdown"), default="text", help="report format")
    parser.add_argument("--output", default=None, help="write the report to this file instead of stdout")
    parser.add_argument("--verbose", action="store_true", help="include passed checks in text and markdown reports")
    parser.add_argument("--only", action="append", default=[], metavar="PREFIX", help="run checks whose id matches PREFIX (repeatable)")
    parser.add_argument("--list-checks", action="store_true", help="list check ids and exit")
    parser.add_argument("--max-artifact-mb", type=float, default=DEFAULT_MAX_ARTIFACT_MB, help=f"size limit for desktop artifacts in MB (default {DEFAULT_MAX_ARTIFACT_MB:g})")
    parser.add_argument("--artifact", action="append", default=[], metavar="PATH", help="built artifact file or directory to size-check (repeatable)")
    parser.add_argument("--source-label", default=None, help="label shown for the audited source in reports (defaults to the resolved path)")
    return parser


def default_root() -> str:
    env = os.environ.get("FORMULARLY_ROOT")
    if env:
        return env
    here = Path(__file__).resolve()
    candidate = here.parent.parent
    if (candidate / "pyproject.toml").exists() or (candidate / "package.json").exists():
        return str(candidate)
    return str(Path.cwd())


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_checks:
        for chk in REGISTRY:
            flag = "delivery" if chk.delivery_only else chk.group
            print(f"{flag:<9} {chk.id:<26} {chk.description}")
        return 0
    if args.delivery and args.repo:
        parser.error("--delivery and --repo are mutually exclusive")
    layout = "delivery" if args.delivery else ("repo" if args.repo else "auto")
    source = args.archive or args.root or default_root()
    path = Path(source)
    if not path.exists():
        print(f"error: input path does not exist: {path}", file=sys.stderr)
        return 2
    try:
        if path.is_dir():
            snap = snapshot_dir(path)
        elif zipfile.is_zipfile(path):
            snap = snapshot_zip(path)
        else:
            print(f"error: input is neither a directory nor a zip archive: {path}", file=sys.stderr)
            return 2
    except Exception as exc:  # noqa: BLE001 - surface unreadable inputs as usage errors
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return 2
    options = Options(
        target_version=args.target_version,
        previous_version=args.previous_version or None,
        layout=layout,
        strict=args.strict,
        verbose=args.verbose,
        max_artifact_mb=args.max_artifact_mb,
        artifacts=list(args.artifact),
        only=list(args.only),
    )
    ctx = Context(snap, options, args.source_label or str(path.resolve()))
    findings = run_checks(ctx)
    counts = summarize(findings)
    exit_code = 1 if counts[FAIL] or (args.strict and counts[WARN]) else 0
    if args.format == "json":
        payload = {
            "schema": 1,
            "name": "formularly-packaging-audit",
            "source": ctx.source_label,
            "layout": ctx.layout,
            "target_version": ctx.target,
            "summary": {
                "checks": counts["total"],
                "passed": counts[PASS],
                "failed": counts[FAIL],
                "warnings": counts[WARN],
                "skipped": counts[SKIP],
                "result": "fail" if counts[FAIL] else "pass",
            },
            "findings": [finding.as_dict() for finding in findings],
        }
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    elif args.format == "markdown":
        text = format_markdown(findings, ctx, args.verbose)
    else:
        text = format_text(findings, ctx, args.verbose)
    try:
        if args.output:
            output_path = Path(args.output)
            if output_path.parent and not output_path.parent.exists():
                output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(text, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(text)
    finally:
        snap.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
