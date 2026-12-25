"""Per-user writable locations for Formularly.

Formularly may be installed in a directory the user cannot write to: a system
package prefix, ``/Applications``, ``Program Files`` or a read-only container
image. Files that change while the application runs therefore belong in the
user's profile, following each platform's conventions:

* Windows: ``%APPDATA%\\Formularly`` for configuration and
  ``%LOCALAPPDATA%\\Formularly`` for data, caches, logs and certificates.
* macOS: ``~/Library/Application Support/Formularly`` for configuration and
  data, ``~/Library/Caches/Formularly`` for caches and
  ``~/Library/Logs/Formularly`` for logs.
* Linux and other freedesktop systems: ``$XDG_CONFIG_HOME/formularly``,
  ``$XDG_DATA_HOME/formularly``, ``$XDG_CACHE_HOME/formularly`` and
  ``$XDG_STATE_HOME/formularly``, with the usual ``~/.config``,
  ``~/.local/share``, ``~/.cache`` and ``~/.local/state`` fallbacks.

Every directory can be redirected from the environment. ``FORMULARLY_HOME``
provides one base directory for everything (``config/``, ``data/``, ``cache/``,
``logs/``, ``tmp/`` and ``data/certificates/`` beneath it), and the individual
variables ``FORMULARLY_CONFIG_DIR``, ``FORMULARLY_DATA_DIR``,
``FORMULARLY_CACHE_DIR``, ``FORMULARLY_LOG_DIR``, ``FORMULARLY_TEMP_DIR`` and
``FORMULARLY_TLS_DIR`` override a single entry. Certificates can also be
supplied directly with ``FORMULARLY_TLS_CERT`` and ``FORMULARLY_TLS_KEY``.

Nothing here creates a directory until :func:`ensure_dir` is called, so
importing the module never touches the file system.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

APP_DIRNAME = 'Formularly'
APP_SLUG = 'formularly'
TLS_CERT_NAME = 'localhost-cert.pem'
TLS_KEY_NAME = 'localhost-key.pem'

_DIR_ENV = {
    'config': 'FORMULARLY_CONFIG_DIR',
    'data': 'FORMULARLY_DATA_DIR',
    'cache': 'FORMULARLY_CACHE_DIR',
    'log': 'FORMULARLY_LOG_DIR',
    'temp': 'FORMULARLY_TEMP_DIR',
    'tls': 'FORMULARLY_TLS_DIR',
}


class StorageError(RuntimeError):
    """A writable per-user directory could not be selected, created or used."""

    def __init__(self, message: str, path: Optional[Path] = None):
        super().__init__(message)
        self.path = Path(path) if path is not None else None


def _norm_platform(platform: Optional[str]) -> str:
    name = (platform or sys.platform or '').lower()
    if name.startswith('win'):
        return 'win32'
    if name == 'darwin':
        return 'darwin'
    return 'linux'


def _env_value(env: Mapping[str, str], name: str) -> Optional[str]:
    value = env.get(name)
    if value is None or not value.strip():
        return None
    return value


def _expand(value: str, home: Path) -> Path:
    if value == '~':
        return home
    if value.startswith('~/') or value.startswith('~\\'):
        return home / value[2:]
    return Path(value)


def _env_path(env: Mapping[str, str], name: str, home: Path) -> Optional[Path]:
    value = _env_value(env, name)
    if value is None:
        return None
    return _expand(value, home)


def _home(home: Optional[Path]) -> Path:
    if home is not None:
        return Path(home)
    try:
        return Path.home()
    except (RuntimeError, KeyError) as exc:
        raise StorageError(
            'Could not determine the home directory; set FORMULARLY_HOME to a writable location.'
        ) from exc


def _default_temp(platform: str, env: Mapping[str, str], home: Path) -> Path:
    if platform == 'win32':
        base = _env_value(env, 'TEMP') or _env_value(env, 'TMP')
        root = _expand(base, home) if base is not None else home / 'AppData' / 'Local' / 'Temp'
        return root / APP_DIRNAME
    base = _env_value(env, 'TMPDIR')
    root = _expand(base, home) if base is not None else Path(tempfile.gettempdir())
    return root / APP_SLUG


def _platform_defaults(platform: str, env: Mapping[str, str], home: Path) -> Dict[str, Path]:
    if platform == 'win32':
        roaming = _env_path(env, 'APPDATA', home) or (home / 'AppData' / 'Roaming')
        local = _env_path(env, 'LOCALAPPDATA', home) or (home / 'AppData' / 'Local')
        data = local / APP_DIRNAME
        return {
            'config': roaming / APP_DIRNAME,
            'data': data,
            'cache': data / 'Cache',
            'log': data / 'Logs',
            'temp': _default_temp(platform, env, home),
            'tls': data / 'certificates',
        }
    if platform == 'darwin':
        support = home / 'Library' / 'Application Support' / APP_DIRNAME
        return {
            'config': support,
            'data': support,
            'cache': home / 'Library' / 'Caches' / APP_DIRNAME,
            'log': home / 'Library' / 'Logs' / APP_DIRNAME,
            'temp': _default_temp(platform, env, home),
            'tls': support / 'certificates',
        }

    def xdg(variable: str, fallback: Path) -> Path:
        raw = _env_value(env, variable)
        base = _env_path(env, variable, home)
        # XDG variables hold POSIX paths; accept them even when this module
        # runs on Windows and `Path` uses the Windows flavour.
        if base is not None and (base.is_absolute() or (raw is not None and raw.startswith('/'))):
            return base
        return home / fallback

    data = xdg('XDG_DATA_HOME', Path('.local') / 'share') / APP_SLUG
    return {
        'config': xdg('XDG_CONFIG_HOME', Path('.config')) / APP_SLUG,
        'data': data,
        'cache': xdg('XDG_CACHE_HOME', Path('.cache')) / APP_SLUG,
        'log': xdg('XDG_STATE_HOME', Path('.local') / 'state') / APP_SLUG,
        'temp': _default_temp(platform, env, home),
        'tls': data / 'certificates',
    }


def user_dirs(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None,
              home: Optional[Path] = None) -> Dict[str, Path]:
    """Return the writable directories for configuration, data, cache, logs, temporary files and certificates."""
    plat = _norm_platform(platform)
    environ = os.environ if env is None else env
    home_path = _home(home)
    dirs = _platform_defaults(plat, environ, home_path)
    base = _env_path(environ, 'FORMULARLY_HOME', home_path)
    if base is not None:
        dirs = {
            'config': base / 'config',
            'data': base / 'data',
            'cache': base / 'cache',
            'log': base / 'logs',
            'temp': base / 'tmp',
            'tls': base / 'data' / 'certificates',
        }
    for key in ('config', 'data', 'cache', 'log', 'temp'):
        override = _env_path(environ, _DIR_ENV[key], home_path)
        if override is not None:
            dirs[key] = override
    tls_override = _env_path(environ, _DIR_ENV['tls'], home_path)
    dirs['tls'] = tls_override if tls_override is not None else dirs['data'] / 'certificates'
    return dirs


def config_dir() -> Path:
    """Directory for user settings."""
    return user_dirs()['config']


def data_dir() -> Path:
    """Directory for data that should persist between runs."""
    return user_dirs()['data']


def cache_dir() -> Path:
    """Directory for files that can be regenerated."""
    return user_dirs()['cache']


def log_dir() -> Path:
    """Directory for diagnostic logs."""
    return user_dirs()['log']


def temp_dir() -> Path:
    """Directory for temporary files."""
    return user_dirs()['temp']


def tls_dir() -> Path:
    """Directory holding the local HTTPS certificate and key."""
    return user_dirs()['tls']


def tls_pair() -> Tuple[Path, Path]:
    """Return the certificate and key paths in the per-user certificate directory."""
    directory = tls_dir()
    return directory / TLS_CERT_NAME, directory / TLS_KEY_NAME


def custom_tls_pair(env: Optional[Mapping[str, str]] = None,
                    home: Optional[Path] = None) -> Optional[Tuple[Path, Path]]:
    """Return an explicit certificate pair from the environment, or ``None``.

    ``FORMULARLY_TLS_CERT`` and ``FORMULARLY_TLS_KEY`` must be set together.
    Leaving both unset selects the per-user certificate directory.
    """
    environ = os.environ if env is None else env
    raw_cert = _env_value(environ, 'FORMULARLY_TLS_CERT')
    raw_key = _env_value(environ, 'FORMULARLY_TLS_KEY')
    if raw_cert is None and raw_key is None:
        return None
    if raw_cert is None or raw_key is None:
        raise StorageError(
            'FORMULARLY_TLS_CERT and FORMULARLY_TLS_KEY must be set together, '
            'or both left unset to use the per-user certificate directory.'
        )
    home_path = _home(home)
    return _expand(raw_cert, home_path), _expand(raw_key, home_path)


def ensure_dir(path: Path, private: bool = True) -> Path:
    """Create ``path`` when missing and confirm that it can be written to.

    Newly created directories are restricted to the current user on POSIX
    systems. A failure raises :class:`StorageError` naming the directory and
    the environment variable that can redirect it.
    """
    target = Path(path)
    if target.exists() and not target.is_dir():
        raise StorageError(f'Storage path {target} exists and is not a directory.', target)
    created = not target.exists()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError(
            f'Cannot create writable directory {target}: {exc}. '
            'Set FORMULARLY_HOME or the matching FORMULARLY_*_DIR variable to a writable location.',
            target,
        ) from exc
    if os.name == 'posix':
        if created and private:
            try:
                os.chmod(target, 0o700)
            except OSError:
                pass
        if not os.access(target, os.W_OK | os.X_OK):
            raise StorageError(
                f'Directory {target} is not writable. '
                'Set FORMULARLY_HOME or the matching FORMULARLY_*_DIR variable to a writable location.',
                target,
            )
    return target


__all__ = [
    'APP_DIRNAME', 'APP_SLUG', 'TLS_CERT_NAME', 'TLS_KEY_NAME', 'StorageError',
    'user_dirs', 'config_dir', 'data_dir', 'cache_dir', 'log_dir', 'temp_dir',
    'tls_dir', 'tls_pair', 'custom_tls_pair', 'ensure_dir',
]
