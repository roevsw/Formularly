"""Per-user paths and settings for opening Formularly equations.

Settings live in a small JSON file in the per-user configuration directory
(``%APPDATA%\\Formularly`` on Windows, ``~/Library/Application Support/Formularly``
on macOS, ``$XDG_CONFIG_HOME/formularly`` elsewhere). ``FORMULARLY_CONFIG_DIR``
and ``FORMULARLY_RUNTIME_DIR`` override the locations, which keeps tests and
portable installs isolated from the user's real configuration.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

APP_NAME = "Formularly"
APP_DIR_NAME = "formularly"
SETTINGS_FILE = "settings.json"
OPEN_MODES = ("panel", "window")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_TTL = 900
MIN_TTL = 30
MAX_TTL = 24 * 60 * 60
DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:*",
    "https://localhost:*",
    "http://127.0.0.1:*",
    "https://127.0.0.1:*",
    "http://[::1]:*",
    "https://[::1]:*",
    "null",
)


class SettingsError(ValueError):
    """Raised when a settings value is outside the accepted shape."""

    def __init__(self, message: str, key: Optional[str] = None):
        super().__init__(message)
        self.key = key


def config_dir(create: bool = False) -> Path:
    override = os.environ.get("FORMULARLY_CONFIG_DIR")
    if override:
        path = Path(override).expanduser()
    elif os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = os.environ.get("XDG_CONFIG_HOME")
        path = (Path(base).expanduser() if base else Path.home() / ".config") / APP_DIR_NAME
    if create:
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return path


def runtime_dir(create: bool = False) -> Path:
    override = os.environ.get("FORMULARLY_RUNTIME_DIR")
    if override:
        path = Path(override).expanduser()
    elif os.name == "nt":
        path = config_dir() / "run"
    else:
        base = os.environ.get("XDG_RUNTIME_DIR")
        slug = f"formularly-{os.getuid()}" if hasattr(os, "getuid") else APP_DIR_NAME
        path = (Path(base).expanduser() / slug) if base else (config_dir() / "run")
    if create:
        try:
            path.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
        except OSError:
            # A configured XDG_RUNTIME_DIR that is not writable falls back to
            # the per-user configuration folder instead of failing to start.
            path = config_dir(create=True) / "run"
            path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write_text(path: "str | os.PathLike[str]", text: str, *, mode: int = 0o600, newline: str = "\n") -> Path:
    """Write ``text`` to ``path`` through a sibling temp file and ``os.replace``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as handle:
            handle.write(text)
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target


def atomic_write_bytes(path: "str | os.PathLike[str]", data: bytes, *, mode: int = 0o600) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target


def _as_bool(value: Any, key: str) -> bool:
    if isinstance(value, bool):
        return value
    raise SettingsError(f"'{key}' must be true or false", key)


def _as_int(value: Any, key: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SettingsError(f"'{key}' must be an integer", key)
    if not (lo <= value <= hi):
        raise SettingsError(f"'{key}' must be between {lo} and {hi}", key)
    return value


@dataclass
class OpenSettings:
    """User-chosen opening behaviour shared by the desktop app and the add-ins."""

    open_mode: str = "panel"           # "panel": beside the document; "window": separate window
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    token_ttl: int = DEFAULT_TTL
    reuse_instance: bool = True
    allowed_origins: List[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_ORIGINS))
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "openMode": self.open_mode,
            "host": self.host,
            "port": self.port,
            "tokenTtl": self.token_ttl,
            "reuseInstance": self.reuse_instance,
            "allowedOrigins": list(self.allowed_origins),
        }
        for key, value in self.extra.items():
            data.setdefault(key, value)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "OpenSettings":
        if not isinstance(data, Mapping):
            raise SettingsError("Settings must be a JSON object")
        known = {"openMode", "open_mode", "host", "port", "tokenTtl", "token_ttl",
                 "reuseInstance", "reuse_instance", "allowedOrigins", "allowed_origins"}
        raw_mode = data.get("openMode", data.get("open_mode", "panel"))
        if raw_mode not in OPEN_MODES:
            raise SettingsError("'openMode' must be 'panel' or 'window'", "openMode")
        host = data.get("host", DEFAULT_HOST)
        if not isinstance(host, str) or not host.strip() or len(host) > 255 or any(c.isspace() for c in host):
            raise SettingsError("'host' must be a host name or address", "host")
        port = _as_int(data.get("port", DEFAULT_PORT), "port", 1, 65535)
        ttl = _as_int(data.get("tokenTtl", data.get("token_ttl", DEFAULT_TTL)), "tokenTtl", MIN_TTL, MAX_TTL)
        reuse = data.get("reuseInstance", data.get("reuse_instance", True))
        reuse = _as_bool(reuse, "reuseInstance")
        origins = data.get("allowedOrigins", data.get("allowed_origins", list(DEFAULT_ALLOWED_ORIGINS)))
        if not isinstance(origins, list) or any(not isinstance(o, str) or not o for o in origins):
            raise SettingsError("'allowedOrigins' must be a list of origin patterns", "allowedOrigins")
        extra = {k: v for k, v in data.items() if k not in known}
        return cls(open_mode=raw_mode, host=host.strip(), port=port, token_ttl=ttl,
                   reuse_instance=reuse, allowed_origins=list(origins), extra=extra)


class SettingsStore:
    """Load and save :class:`OpenSettings` atomically."""

    def __init__(self, path: "str | os.PathLike[str] | None" = None):
        self.path = Path(path) if path is not None else (config_dir() / SETTINGS_FILE)

    def load(self) -> OpenSettings:
        if not self.path.exists():
            return OpenSettings()
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SettingsError(f"Could not read settings file: {exc}") from exc
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise SettingsError(f"Settings file is not valid JSON: {exc}") from exc
        return OpenSettings.from_dict(data)

    def save(self, settings: OpenSettings) -> OpenSettings:
        if not isinstance(settings, OpenSettings):
            raise SettingsError("Expected OpenSettings")
        atomic_write_text(self.path, json.dumps(settings.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        return settings

    def update(self, **changes: Any) -> OpenSettings:
        aliases = {
            "open_mode": "openMode", "token_ttl": "tokenTtl",
            "reuse_instance": "reuseInstance", "allowed_origins": "allowedOrigins",
        }
        current = self.load().to_dict()
        for key, value in changes.items():
            if value is None:
                continue
            current[aliases.get(key, key)] = value
        updated = OpenSettings.from_dict(current)
        self.save(updated)
        return updated

    def set_open_mode(self, mode: str) -> OpenSettings:
        if mode not in OPEN_MODES:
            raise SettingsError("'openMode' must be 'panel' or 'window'", "openMode")
        return self.update(openMode=mode)

    def get_open_mode(self) -> str:
        return self.load().open_mode

    def web_base(self, settings: Optional[OpenSettings] = None) -> str:
        s = settings or self.load()
        host = s.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{s.port}"
