"""Shared local-server launcher for the browser end-to-end scripts.

Every script starts a local Formularly server on a free port in its own
temporary user profile (HOME, LOCALAPPDATA, APPDATA, XDG and FORMULARLY_*
locations plus ``--state-dir``), waits until ``/api/health`` answers and stops
the process again.  By default the server is the native ``formularly`` binary
(``formularly serve``); the Python development server is available only as an
explicit fallback through ``FORMULARLY_E2E_SERVER=python`` (or ``--server
python`` on the runner).

The native binary is located through ``FORMULARLY_BIN``, the Cargo target
directory, the repository ``target`` folders or ``PATH``.  Pass
``server="native"`` and ``binary=None`` to use the same resolution.
"""
from __future__ import annotations

import contextlib
import json
import mimetypes
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[2]
_TESTS_DIR = ROOT / "tests"
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import (  # noqa: E402
    assert_isolated_env,
    isolated_profile,
)

NATIVE = "native"
PYTHON = "python"
MODES = (NATIVE, PYTHON)


def free_port() -> int:
    """Return an unused TCP port on the loopback interface."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _platform_binary_name() -> str:
    return "formularly.exe" if os.name == "nt" else "formularly"


def find_native_binary(root: Path | str | None = None, explicit: str | Path | None = None) -> Path:
    """Locate the native ``formularly`` executable or raise a clear error."""
    root_path = Path(root or ROOT)
    name = _platform_binary_name()
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_bin = os.environ.get("FORMULARLY_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    target_dir = os.environ.get("CARGO_TARGET_DIR")
    if target_dir:
        candidates.append(Path(target_dir) / "release" / name)
        candidates.append(Path(target_dir) / "debug" / name)
    candidates.extend(
        [
            root_path / "target" / "release" / name,
            root_path / "target" / "debug" / name,
            root_path / "native" / "target" / "release" / name,
            root_path / "native" / "target" / "debug" / name,
        ]
    )
    on_path = shutil.which("formularly")
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise RuntimeError(
        "native formularly binary not found; build it with "
        "`cargo build --release -p formularly-cli -p formularly-desktop`, "
        "set FORMULARLY_BIN to its path, or select the Python development "
        "server with FORMULARLY_E2E_SERVER=python"
    )


def selected_mode(mode: str | None = None) -> str:
    """Resolve the server mode from the argument or ``FORMULARLY_E2E_SERVER``."""
    value = (mode or os.environ.get("FORMULARLY_E2E_SERVER") or NATIVE).strip().lower()
    if value not in MODES:
        raise RuntimeError(f"unknown server mode {value!r}; expected one of: {', '.join(MODES)}")
    return value


def _wait_for_health(base: str, proc: subprocess.Popen, log_path: Path, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            health_req = urllib.request.Request(base + "/api/health", headers={"X-Formularly-Client": "local"})
            with urllib.request.urlopen(health_req, timeout=1.0) as response:
                health = json.loads(response.read().decode("utf-8"))
            if health.get("ok") is True and health.get("name") == "Formularly":
                return health
        except Exception as exc:  # server still starting
            last_error = exc
        time.sleep(0.1)
    log = ""
    if log_path.is_file():
        try:
            log = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
        except OSError:
            log = ""
    detail = f": {last_error}" if last_error else ""
    raise RuntimeError(
        f"server did not become ready within {timeout:.0f}s (exit {proc.poll()}){detail}"
        + (f"\nserver output:\n{log}" if log else "")
    )


class LocalServer:
    """Running server process and the address it listens on."""

    def __init__(self, base: str, mode: str, command: list[str], process: subprocess.Popen,
                 state_dir: Path, health: dict, binary: Path | None = None):
        self.base = base
        self.mode = mode
        self.command = command
        self.process = process
        self.state_dir = state_dir
        self.health = health
        self.binary = binary

    def stop(self) -> None:
        proc = self.process
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    def __enter__(self) -> "LocalServer":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()


@contextlib.contextmanager
def running_server(root: Path | str | None = None, mode: str | None = None,
                   binary: str | Path | None = None, health_timeout: float = 40.0,
                   label: str = "e2e"):
    """Start a local server in its own temporary profile and stop it on exit."""
    root_path = Path(root or ROOT).resolve()
    chosen = selected_mode(mode)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    with isolated_profile(f"formularly-e2e-{label}-") as profile:
        state_dir = profile.runtime
        env = profile.env(base=os.environ.copy())
        assert_isolated_env(env, profile.root)
        binary_path: Path | None = None
        if chosen == NATIVE:
            binary_path = find_native_binary(root_path, binary)
            command = [
                str(binary_path),
                "serve",
                "--host", "127.0.0.1",
                "--port", str(port),
                "--quiet",
                "--no-browser",
                "--new-instance",
                "--state-dir", str(state_dir),
                "--app-dir", str(root_path),
                "--repo", str(root_path),
            ]
            cwd = str(root_path)
        else:
            command = [
                sys.executable,
                "-m",
                "equation_editor",
                "serve",
                "--host", "127.0.0.1",
                "--port", str(port),
                "--quiet",
            ]
            existing_pythonpath = env.get("PYTHONPATH")
            env["PYTHONPATH"] = str(root_path) + (
                os.pathsep + existing_pythonpath if existing_pythonpath else ""
            )
            cwd = str(root_path)
        if chosen == NATIVE:
            if "--state-dir" not in command or command[command.index("--state-dir") + 1] != str(state_dir):
                raise AssertionError("the native server command lost its temporary state folder")
        log_path = state_dir / "server.log"
        with open(log_path, "wb") as log_file:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        try:
            health = _wait_for_health(base, process, log_path, health_timeout)
        except Exception:
            try:
                process.terminate()
                process.wait(timeout=5)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
            raise
        server = LocalServer(base, chosen, command, process, state_dir, health, binary_path)
        try:
            yield server
        finally:
            server.stop()


def server_summary(server: LocalServer) -> str:
    """One-line description of the server a script exercised."""
    if server.mode == NATIVE:
        return f"native server: {server.binary} (Formularly {server.health.get('version', '?')})"
    return f"Python development server (Formularly {server.health.get('version', '?')})"


def _fixture_response(root: Path, url: str) -> tuple[int, str, bytes]:
    path = unquote(urlparse(url).path)
    relative = path.lstrip("/")
    target = (root / relative).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return 403, "text/plain; charset=utf-8", b"forbidden"
    if not target.is_file():
        if target.is_dir() and (target / "index.html").is_file():
            target = target / "index.html"
        else:
            return 404, "text/plain; charset=utf-8", b"not found"
    content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if target.suffix in (".js", ".mjs"):
        content_type = "text/javascript; charset=utf-8"
    elif target.suffix == ".css":
        content_type = "text/css; charset=utf-8"
    elif target.suffix == ".html":
        content_type = "text/html; charset=utf-8"
    elif target.suffix == ".json":
        content_type = "application/json; charset=utf-8"
    return 200, content_type, target.read_bytes()


# The left Template Palette and Symbols list start hidden (View menu toggles them).
# Scripts that work with them show them once per tab, before the page loads; a
# later View toggle in the same tab is left alone.
SHOW_PALETTES_JS = """
(() => {
  try {
    if (sessionStorage.getItem('__e2e_palettes')) return;
    sessionStorage.setItem('__e2e_palettes', '1');
    const view = JSON.parse(localStorage.getItem('eqe.view') || '{}') || {};
    view.symbolPalettes = true;
    view.templatePalettes = true;
    localStorage.setItem('eqe.view', JSON.stringify(view));
  } catch (error) { /* storage unavailable */ }
})();
"""


def show_palettes(context):
    """Show the left palettes in every new page of ``context`` (sync or async API)."""
    return context.add_init_script(SHOW_PALETTES_JS)


def route_fixtures_sync(page, root: Path | str | None = None) -> None:
    """Serve ``tests/fixtures/...`` from disk while everything else uses the server."""
    root_path = Path(root or ROOT).resolve()

    def handler(route):
        status, content_type, body = _fixture_response(root_path, route.request.url)
        route.fulfill(status=status, content_type=content_type, body=body)

    page.route("**/tests/fixtures/**", handler)


def route_fixtures_async(page, root: Path | str | None = None) -> None:
    """Async variant of :func:`route_fixtures_sync` for asyncio Playwright scripts."""
    root_path = Path(root or ROOT).resolve()

    async def handler(route):
        status, content_type, body = _fixture_response(root_path, route.request.url)
        await route.fulfill(status=status, content_type=content_type, body=body)

    return page.route("**/tests/fixtures/**", handler)
