"""Isolated per-user folders and a guard for the real ones.

Every test process, launcher helper and local server started by the suites
gets its own temporary tree for the per-user locations Formularly uses:
configuration, data, cache, logs, runtime state, certificates and temporary
files.  ``RealProfileGuard`` snapshots the user's real Formularly folders
before a test starts and fails the test when any file or directory there is
created, changed or removed.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import site
import tempfile
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Optional

APP_DIRNAME = "Formularly"
APP_SLUG = "formularly"

# Per-user locations passed to every child process started by the tests.
PROFILE_ENV_KEYS = (
    "HOME",
    "USERPROFILE",
    "LOCALAPPDATA",
    "APPDATA",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "XDG_RUNTIME_DIR",
    "TMPDIR",
    "TEMP",
    "TMP",
    "FORMULARLY_HOME",
    "FORMULARLY_CONFIG_DIR",
    "FORMULARLY_DATA_DIR",
    "FORMULARLY_CACHE_DIR",
    "FORMULARLY_LOG_DIR",
    "FORMULARLY_TEMP_DIR",
    "FORMULARLY_TLS_DIR",
    "FORMULARLY_RUNTIME_DIR",
)

_SELECTOR_KEYS = ("FORMULARLY_BIN", "FORMULARLY_E2E_SERVER")


def _original_user_site() -> Optional[str]:
    try:
        path = site.getusersitepackages()
    except Exception:
        return None
    if path and os.path.isdir(path):
        return path
    return None


def _original_playwright_browsers() -> Optional[str]:
    explicit = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if explicit and os.path.isdir(explicit):
        return explicit
    home_text = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if not home_text:
        return None
    home = Path(home_text)
    candidates = [
        Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "ms-playwright",
        home / "Library" / "Caches" / "ms-playwright",
        Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "ms-playwright",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return str(candidate)
    return None


def _original_node() -> Optional[str]:
    for key in ("NODE", "NODE_BIN"):
        value = os.environ.get(key)
        if value and os.path.isfile(value):
            return value
    home_text = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if not home_text:
        return None
    home = Path(home_text)
    for candidate in (
        home / ".local" / "node" / "bin" / "node",
        home / ".local" / "node" / "bin" / "node.exe",
        home / ".local" / "bin" / "node",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


ORIGINAL_USER_SITE = _original_user_site()
ORIGINAL_PLAYWRIGHT_BROWSERS = _original_playwright_browsers()
ORIGINAL_NODE = _original_node()
COMPAT_ENV_KEYS = ("PYTHONPATH", "PLAYWRIGHT_BROWSERS_PATH", "NODE")


def add_original_user_site(env: dict[str, str]) -> dict[str, str]:
    """Keep user-site packages, Playwright browsers and Node reachable when HOME changes."""
    if ORIGINAL_USER_SITE:
        parts = [part for part in env.get("PYTHONPATH", "").split(os.pathsep) if part]
        if ORIGINAL_USER_SITE not in parts:
            parts.append(ORIGINAL_USER_SITE)
        env["PYTHONPATH"] = os.pathsep.join(parts)
    if ORIGINAL_PLAYWRIGHT_BROWSERS and not env.get("PLAYWRIGHT_BROWSERS_PATH"):
        env["PLAYWRIGHT_BROWSERS_PATH"] = ORIGINAL_PLAYWRIGHT_BROWSERS
    if ORIGINAL_NODE and not env.get("NODE"):
        env["NODE"] = ORIGINAL_NODE
    return env


def _normalized(value: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(value)))


def _within(path: str | os.PathLike[str], root: str | os.PathLike[str]) -> bool:
    left = _normalized(path)
    right = _normalized(root)
    try:
        return os.path.commonpath([left, right]) == right
    except ValueError:
        return False


class IsolatedProfile:
    """A temporary user profile holding every Formularly location."""

    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)
        self.home = self.root / "home"
        self.local = self.root / "local"
        self.roaming = self.root / "roaming"
        self.config = self.root / "config"
        self.data = self.root / "data"
        self.cache = self.root / "cache"
        self.logs = self.root / "logs"
        self.temp = self.root / "tmp"
        self.tls = self.root / "tls"
        self.runtime = self.root / "runtime"
        self.formularly_home = self.root / "formularly-home"
        self.xdg_config = self.root / "xdg-config"
        self.xdg_data = self.root / "xdg-data"
        self.xdg_cache = self.root / "xdg-cache"
        self.xdg_state = self.root / "xdg-state"
        self.xdg_runtime = self.root / "xdg-runtime"
        self.system_tmp = self.root / "system-tmp"

    def create(self) -> "IsolatedProfile":
        for path in (
            self.home,
            self.local,
            self.roaming,
            self.config,
            self.data,
            self.cache,
            self.logs,
            self.temp,
            self.tls,
            self.runtime,
            self.formularly_home,
            self.xdg_config,
            self.xdg_data,
            self.xdg_cache,
            self.xdg_state,
            self.xdg_runtime,
            self.system_tmp,
        ):
            path.mkdir(parents=True, exist_ok=True)
        for path in (self.config, self.data, self.runtime, self.xdg_runtime, self.xdg_state):
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
        return self

    def env_values(self) -> dict[str, str]:
        return {
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "LOCALAPPDATA": str(self.local),
            "APPDATA": str(self.roaming),
            "XDG_CONFIG_HOME": str(self.xdg_config),
            "XDG_DATA_HOME": str(self.xdg_data),
            "XDG_CACHE_HOME": str(self.xdg_cache),
            "XDG_STATE_HOME": str(self.xdg_state),
            "XDG_RUNTIME_DIR": str(self.xdg_runtime),
            "TMPDIR": str(self.system_tmp),
            "TEMP": str(self.system_tmp),
            "TMP": str(self.system_tmp),
            "FORMULARLY_HOME": str(self.formularly_home),
            "FORMULARLY_CONFIG_DIR": str(self.config),
            "FORMULARLY_DATA_DIR": str(self.data),
            "FORMULARLY_CACHE_DIR": str(self.cache),
            "FORMULARLY_LOG_DIR": str(self.logs),
            "FORMULARLY_TEMP_DIR": str(self.temp),
            "FORMULARLY_TLS_DIR": str(self.tls),
            "FORMULARLY_RUNTIME_DIR": str(self.runtime),
            "FORMULARLY_NO_BROWSER": "1",
        }

    def env(self, base: Optional[Mapping[str, str]] = None) -> dict[str, str]:
        env = dict(os.environ if base is None else base)
        for key in list(env):
            if key.startswith("FORMULARLY_") and key not in _SELECTOR_KEYS:
                env.pop(key, None)
        env.update(self.env_values())
        return add_original_user_site(env)


@contextlib.contextmanager
def isolated_profile(prefix: str = "formularly-test-") -> Iterator[IsolatedProfile]:
    root = Path(tempfile.mkdtemp(prefix=prefix))
    profile = IsolatedProfile(root).create()
    try:
        yield profile
    finally:
        shutil.rmtree(root, ignore_errors=True)


_ALLOWED_EXTRA_FORMULARLY = {"FORMULARLY_NO_BROWSER", "FORMULARLY_BIN", "FORMULARLY_E2E_SERVER"}


def assert_isolated_env(env: Mapping[str, str], root: str | os.PathLike[str]) -> None:
    """Fail when any per-user location of *env* points outside *root*."""
    missing = []
    leaks = []
    extras = []
    for key in PROFILE_ENV_KEYS:
        value = env.get(key)
        if not value or not str(value).strip():
            missing.append(key)
        elif not _within(value, root):
            leaks.append(f"{key}={value}")
    for key in env:
        if (key.startswith("FORMULARLY_")
                and key not in PROFILE_ENV_KEYS
                and key not in _ALLOWED_EXTRA_FORMULARLY):
            extras.append(key)
    if missing or leaks or extras:
        detail = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if leaks:
            detail.append("outside the temporary profile: " + ", ".join(leaks))
        if extras:
            detail.append("unexpected overrides: " + ", ".join(sorted(extras)))
        raise AssertionError(
            "the child process environment is not isolated (" + "; ".join(detail) + ")"
        )


def _homes(env: Mapping[str, str]) -> list[Path]:
    homes: list[Path] = []
    seen: set[str] = set()
    for key in ("HOME", "USERPROFILE"):
        value = env.get(key)
        if value and str(value).strip():
            path = Path(value)
            normalized = _normalized(path)
            if normalized not in seen:
                seen.add(normalized)
                homes.append(path)
    if not homes:
        try:
            homes.append(Path.home())
        except Exception:
            pass
    return homes


def real_profile_paths(env: Optional[Mapping[str, str]] = None) -> list[Path]:
    """The per-user Formularly folders the current environment would use."""
    values = dict(os.environ if env is None else env)
    homes = _homes(values)
    roots: list[Path] = []

    def add(path: Path | str | None) -> None:
        if path is None:
            return
        text = os.fspath(path)
        if not text or not text.strip():
            return
        roots.append(Path(text))

    for home in homes:
        add(home / "AppData" / "Local" / APP_DIRNAME)
        add(home / "AppData" / "Roaming" / APP_DIRNAME)
        add(home / "Library" / "Application Support" / APP_DIRNAME)
        add(home / "Library" / "Caches" / APP_DIRNAME)
        add(home / "Library" / "Logs" / APP_DIRNAME)
        add(Path(values.get("XDG_CONFIG_HOME") or home / ".config") / APP_SLUG)
        add(Path(values.get("XDG_DATA_HOME") or home / ".local" / "share") / APP_SLUG)
        add(Path(values.get("XDG_CACHE_HOME") or home / ".cache") / APP_SLUG)
        add(Path(values.get("XDG_STATE_HOME") or home / ".local" / "state") / APP_SLUG)

    local = values.get("LOCALAPPDATA")
    if local and local.strip():
        add(Path(local) / APP_DIRNAME)
    roaming = values.get("APPDATA")
    if roaming and roaming.strip():
        add(Path(roaming) / APP_DIRNAME)
    if not homes:
        for variable, suffix in (("XDG_CONFIG_HOME", APP_SLUG), ("XDG_DATA_HOME", APP_SLUG),
                                  ("XDG_CACHE_HOME", APP_SLUG), ("XDG_STATE_HOME", APP_SLUG)):
            if values.get(variable):
                add(Path(values[variable]) / suffix)
    xdg_runtime = values.get("XDG_RUNTIME_DIR")
    if xdg_runtime and xdg_runtime.strip():
        add(Path(xdg_runtime) / APP_SLUG)
        if hasattr(os, "getuid"):
            add(Path(xdg_runtime) / f"{APP_SLUG}-{os.getuid()}")

    explicit = (
        "FORMULARLY_HOME",
        "FORMULARLY_CONFIG_DIR",
        "FORMULARLY_DATA_DIR",
        "FORMULARLY_CACHE_DIR",
        "FORMULARLY_LOG_DIR",
        "FORMULARLY_TEMP_DIR",
        "FORMULARLY_TLS_DIR",
        "FORMULARLY_RUNTIME_DIR",
    )
    for key in explicit:
        value = values.get(key)
        if value and str(value).strip():
            add(Path(value))

    unique: list[Path] = []
    seen: set[str] = set()
    for path in roots:
        key = _normalized(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


_MAX_HASH_BYTES = 8 * 1024 * 1024


def _entry_fingerprint(path: Path) -> tuple:
    try:
        info = os.lstat(path)
    except OSError as error:
        return ("unreadable", error.errno)
    if os.path.islink(path):
        try:
            return ("symlink", os.readlink(path))
        except OSError:
            return ("symlink", "")
    if os.path.isdir(path):
        return ("dir",)
    digest = None
    if info.st_size <= _MAX_HASH_BYTES:
        try:
            hasher = hashlib.sha256()
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    hasher.update(chunk)
            digest = hasher.hexdigest()
        except OSError:
            digest = None
    return ("file", info.st_size, info.st_mtime_ns, digest)


def snapshot_paths(paths: Iterable[Path]) -> dict[str, Optional[dict[str, tuple]]]:
    snapshot: dict[str, Optional[dict[str, tuple]]] = {}
    for root in paths:
        key = os.fspath(root)
        if not root.exists() and not root.is_symlink():
            snapshot[key] = None
            continue
        if root.is_file() or root.is_symlink():
            snapshot[key] = {"": _entry_fingerprint(root)}
            continue
        entries: dict[str, tuple] = {}
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            base = Path(dirpath)
            for name in dirnames:
                path = base / name
                rel = path.relative_to(root).as_posix()
                entries[rel + "/"] = _entry_fingerprint(path)
            for name in filenames:
                path = base / name
                rel = path.relative_to(root).as_posix()
                entries[rel] = _entry_fingerprint(path)
        snapshot[key] = entries
    return snapshot


def _describe_changes(
    before: dict[str, Optional[dict[str, tuple]]],
    after: dict[str, Optional[dict[str, tuple]]],
) -> list[str]:
    changes: list[str] = []
    for root in sorted(set(before) | set(after)):
        old = before.get(root)
        new = after.get(root)
        if old == new:
            continue
        if old is None:
            changes.append(f"{root}: new folder or file")
            continue
        if new is None:
            changes.append(f"{root}: removed")
            continue
        old_entries = old or {}
        new_entries = new or {}
        for rel in sorted(set(old_entries) | set(new_entries)):
            was = old_entries.get(rel)
            now = new_entries.get(rel)
            if was == now:
                continue
            label = f"{root}{os.sep}{rel}".rstrip(os.sep)
            if was is None:
                changes.append(f"{label}: created")
            elif now is None:
                changes.append(f"{label}: removed")
            else:
                changes.append(f"{label}: changed")
    return changes


class RealProfileGuard:
    """Snapshot the real Formularly folders and fail when they change."""

    def __init__(
        self,
        env: Optional[Mapping[str, str]] = None,
        extra_paths: Iterable[Path] = (),
    ):
        self.paths = real_profile_paths(env) + list(extra_paths)
        self._before: Optional[dict[str, Optional[dict[str, tuple]]]] = None
        self._after: Optional[dict[str, Optional[dict[str, tuple]]]] = None

    def __enter__(self) -> "RealProfileGuard":
        self._before = snapshot_paths(self.paths)
        return self

    def changed(self) -> list[str]:
        if self._before is None:
            return []
        if self._after is None:
            self._after = snapshot_paths(self.paths)
        return _describe_changes(self._before, self._after)

    def assert_unchanged(self, context: str = "") -> None:
        changes = self.changed()
        if changes:
            shown = changes[:20]
            more = "" if len(changes) <= len(shown) else f" (and {len(changes) - len(shown)} more)"
            prefix = f"{context}: " if context else ""
            raise AssertionError(
                f"{prefix}a real Formularly folder was changed while the tests ran; "
                "tests must use their own temporary folders: "
                + "; ".join(shown)
                + more
            )

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self.assert_unchanged()
        return False


def _strict_profile_guard_enabled() -> bool:
    value = os.environ.get("FORMULARLY_GUARD_REAL_PROFILE", "").strip().lower()
    return value not in ("", "0", "false", "no", "off")


def module_isolation(prefix: str = "formularly-test-"):
    """Return ``setUpModule``/``tearDownModule`` isolating a test module.

    The module's tests run with every per-user Formularly location pointing
    at a fresh temporary tree.  Setting ``FORMULARLY_GUARD_REAL_PROFILE=1``
    also snapshots the user's real folders and fails when they change.
    """
    state: dict = {}

    def setUpModule() -> None:
        root = Path(tempfile.mkdtemp(prefix=prefix))
        profile = IsolatedProfile(root).create()
        touched = set(PROFILE_ENV_KEYS) | {"FORMULARLY_NO_BROWSER", *COMPAT_ENV_KEYS}
        previous = {
            key: value for key, value in os.environ.items()
            if key.startswith("FORMULARLY_") or key in touched
        }
        state.update(root=root, previous=previous, guard=None)
        if _strict_profile_guard_enabled():
            guard = RealProfileGuard()
            guard.__enter__()
            state["guard"] = guard
        for key in list(os.environ):
            if key.startswith("FORMULARLY_") and key not in _SELECTOR_KEYS:
                os.environ.pop(key, None)
        values = profile.env_values()
        for key, value in values.items():
            if key in PROFILE_ENV_KEYS or key == "FORMULARLY_NO_BROWSER":
                os.environ[key] = value
        env = add_original_user_site(dict(os.environ))
        for key in COMPAT_ENV_KEYS:
            if env.get(key):
                os.environ[key] = env[key]
        assert_isolated_env(os.environ, root)

    def tearDownModule() -> None:
        guard = state.pop("guard", None)
        root = state.pop("root", None)
        previous = state.pop("previous", {})
        try:
            if guard is not None:
                guard.assert_unchanged("module teardown")
        finally:
            restore_keys = set(PROFILE_ENV_KEYS) | {"FORMULARLY_NO_BROWSER", *COMPAT_ENV_KEYS}
            for key in list(os.environ):
                if key.startswith("FORMULARLY_") or key in restore_keys:
                    os.environ.pop(key, None)
            os.environ.update(previous)
            if root is not None:
                shutil.rmtree(root, ignore_errors=True)

    return setUpModule, tearDownModule
