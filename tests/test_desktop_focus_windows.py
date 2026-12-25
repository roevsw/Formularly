"""End-to-end tests of focus windows in the native desktop shell.

Starts the real ``formularly serve`` service and the ``formularly-desktop``
shell with a stand-in native window host that speaks the window-host control
protocol, then checks that detaching a tool asks the window host for a new
native window (never a browser window), that the service relays focus requests
to the running shell, that the command-line service can ask the window host
directly, and that a standalone service reports that no window host is
managing it. Every test uses temporary configuration, runtime and data
folders.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOLS = [
    "equation",
    "calculator",
    "chemistry",
    "solve",
    "graph",
    "handwriting",
    "library",
    "periodic",
    "history",
]
SIZES = {
    "equation": (980, 760),
    "calculator": (620, 820),
    "chemistry": (920, 760),
    "solve": (960, 760),
    "graph": (960, 760),
    "handwriting": (960, 760),
    "library": (960, 760),
    "periodic": (1240, 840),
    "history": (760, 760),
}
LABELS = {
    "equation": "Equation editor",
    "calculator": "Calculator",
    "chemistry": "Chemistry",
    "solve": "Solve & Steps",
    "graph": "Graph",
    "handwriting": "Handwriting",
    "library": "Library",
    "periodic": "Periodic table",
    "history": "History",
}


def find_binary(name: str) -> Path | None:
    candidates: list[Path] = []
    key = "FORMULARLY_BIN" if name == "formularly" else "FORMULARLY_DESKTOP_BIN"
    override = os.environ.get(key)
    if override:
        candidates.append(Path(override))
    for folder in ("release", "debug"):
        candidates.append(REPO / "target" / folder / name)
        candidates.append(REPO / "native" / "target" / folder / name)
    on_path = shutil.which(name)
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def http_json(port: int, method: str, path: str, payload: dict | None = None):
    data = None
    headers = {"X-Formularly-Client": "local"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8")
        try:
            return error.code, json.loads(body)
        except json.JSONDecodeError:
            return error.code, {"raw": body}


def wait_until(timeout: float, check):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = check()
        except Exception as error:  # noqa: BLE001 - reported with the deadline
            last = error
            value = None
        if value:
            return value
        time.sleep(0.05)
    if last is not None:
        raise AssertionError(f"condition not met within {timeout}s: {last}")
    raise AssertionError(f"condition not met within {timeout}s")


def stop_process(process: subprocess.Popen, timeout: float = 15) -> tuple[int | None, str, str]:
    """Wait for the process to finish; stop it only if it is still running."""
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate(timeout=timeout)
    return process.returncode, stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace")


class MockWindowHost:
    """Stand-in for the native window host: records control requests."""

    def __init__(self, runtime_dir: Path) -> None:
        self.runtime_dir = runtime_dir
        self.secret = "window-host-secret"
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._listener = socket.socket()
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(8)
        self._listener.settimeout(0.1)
        self.port = self._listener.getsockname()[1]
        record = {
            "version": 1,
            "service": "formularly-window-host",
            "protocol": 1,
            "pid": os.getpid(),
            "port": self.port,
            "secret": self.secret,
            "baseUrl": "http://127.0.0.1:8000/",
            "started": 0,
            "appVersion": "0.4.1.0",
        }
        runtime_dir.mkdir(parents=True, exist_ok=True)
        (runtime_dir / "window-host.json").write_text(json.dumps(record), encoding="utf-8")
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                connection, _ = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with connection:
                connection.settimeout(3)
                buffer = b""
                while b"\n" not in buffer:
                    try:
                        chunk = connection.recv(4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    buffer += chunk
                line = buffer.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
                if line:
                    try:
                        request = json.loads(line)
                    except json.JSONDecodeError:
                        request = {"raw": line}
                    with self._lock:
                        self.requests.append(request)
                    reply = {"ok": True, "opened": "opened", "windowId": 11}
                    try:
                        connection.sendall((json.dumps(reply) + "\n").encode("utf-8"))
                    except OSError:
                        pass

    def recorded(self) -> list[dict]:
        with self._lock:
            return list(self.requests)

    def remove_record(self) -> None:
        (self.runtime_dir / "window-host.json").unlink(missing_ok=True)

    def close(self) -> None:
        self._stop.set()
        try:
            self._listener.close()
        except OSError:
            pass
        self._thread.join(timeout=2)


class Workspace:
    """Temporary folders and a recording stand-in browser."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="formularly-focus-windows-"))
        self.config = self.root / "config"
        self.runtime = self.root / "runtime"
        self.data = self.root / "data"
        for folder in (self.config, self.runtime, self.data):
            folder.mkdir(parents=True, exist_ok=True)
        self.browser_log = self.root / "browser.log"
        self.browser = self.root / "fake-browser"
        self.browser.write_text(
            "#!/bin/sh\n"
            f"{{ for arg in \"$@\"; do printf '%s\\n' \"$arg\"; done; echo ---; }} >> '{self.browser_log}'\n",
            encoding="utf-8",
        )
        self.browser.chmod(0o755)
        self.processes: list[subprocess.Popen] = []

    def env(self, **extra: str) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "FORMULARLY_CONFIG_DIR": str(self.config),
                "FORMULARLY_RUNTIME_DIR": str(self.runtime),
                "FORMULARLY_DATA_DIR": str(self.data),
                "FORMULARLY_BROWSER": str(self.browser),
                "FORMULARLY_PROBE_TIMEOUT": "0.4",
                "FORMULARLY_STARTUP_TIMEOUT": "15",
                "FORMULARLY_NO_BROWSER": "",
            }
        )
        env.update(extra)
        return env

    def spawn(self, command: list[str], env: dict[str, str]) -> subprocess.Popen:
        process = subprocess.Popen(
            command,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
        )
        self.processes.append(process)
        return process

    def browser_launches(self) -> list[list[str]]:
        if not self.browser_log.is_file():
            return []
        groups: list[list[str]] = []
        current: list[str] = []
        for line in self.browser_log.read_text(encoding="utf-8").splitlines():
            if line == "---":
                groups.append(current)
                current = []
            else:
                current.append(line)
        return groups

    def cleanup(self) -> None:
        for process in self.processes:
            if process.poll() is None:
                process.kill()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        shutil.rmtree(self.root, ignore_errors=True)


def read_record(runtime: Path) -> dict:
    record_path = runtime / "desktop-instance.json"
    if not record_path.is_file():
        return {}
    try:
        return json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


@unittest.skipUnless(os.name == "posix", "the window-host test uses a POSIX stand-in")
class DesktopFocusWindowsTest(unittest.TestCase):
    desktop_binary: Path | None = None
    service_binary: Path | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.desktop_binary = find_binary("formularly-desktop")
        cls.service_binary = find_binary("formularly")
        if not cls.desktop_binary or not cls.service_binary:
            raise unittest.SkipTest("native formularly and formularly-desktop binaries are not built")

    def setUp(self) -> None:
        self.workspace = Workspace()
        self.addCleanup(self.workspace.cleanup)

    def assert_window_request(self, request: dict, url: str, tool: str, secret: str) -> None:
        width, height = SIZES[tool]
        self.assertEqual(request.get("secret"), secret, request)
        self.assertEqual(request.get("action"), "open-new", request)
        self.assertEqual(request.get("url"), url, request)
        self.assertEqual(request.get("width"), width, request)
        self.assertEqual(request.get("height"), height, request)
        self.assertEqual(request.get("minWidth"), 320, request)
        self.assertEqual(request.get("minHeight"), 320, request)
        self.assertEqual(request.get("title"), f"{LABELS[tool]} — Formularly", request)
        self.assertNotIn("shutdownOnExit", request)

    def start_shell(self, host: MockWindowHost) -> tuple[subprocess.Popen, dict, int]:
        env = self.workspace.env()
        process = self.workspace.spawn(
            [
                str(self.desktop_binary),
                "--port",
                "0",
                "--server-bin",
                str(self.service_binary),
            ],
            env,
        )
        record = wait_until(20, lambda: read_record(self.workspace.runtime) or None)
        record = read_record(self.workspace.runtime)
        self.assertTrue(record.get("url", "").startswith("http://127.0.0.1:"), record)
        # `port` in the record is the shell's loopback channel; the editor
        # service answers on the port named in the record's address.
        scheme, rest = record["url"].split("://", 1)
        hostport = rest.split("/", 1)[0]
        port = int(hostport.rsplit(":", 1)[1])
        wait_until(10, lambda: http_json(port, "GET", "/api/health")[0] == 200)
        # The main window is requested from the window host, never a browser.
        wait_until(10, lambda: len(host.recorded()) >= 1)
        self.assertEqual(host.recorded()[0].get("action"), "open", host.recorded()[0])
        self.assertEqual(host.recorded()[0].get("url"), record["url"])
        self.assertEqual(self.workspace.browser_launches(), [], "no browser window may start")
        return process, record, port

    def test_detach_asks_the_native_window_host_for_a_new_window(self) -> None:
        host = MockWindowHost(self.workspace.runtime)
        self.addCleanup(host.close)
        process, record, port = self.start_shell(host)
        base = record["url"]

        status, body = http_json(port, "GET", "/api/desktop/status")
        self.assertEqual(status, 200, body)
        self.assertEqual(body.get("desktop"), True)
        self.assertEqual(body.get("desktopShell"), True)
        self.assertEqual(body.get("tools"), TOOLS)
        for tool, (width, height) in SIZES.items():
            self.assertEqual(body.get("sizes", {}).get(tool), [width, height])

        count = len(host.recorded())
        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "calculator"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body.get("ok"), True, body)
        self.assertEqual(body.get("opened"), "app", body)
        self.assertEqual(body.get("url"), f"{base}?focus=calculator")
        requests = wait_until(5, lambda: host.recorded()[count:] or None)
        self.assertEqual(len(requests), 1)
        self.assert_window_request(requests[0], f"{base}?focus=calculator", "calculator", host.secret)
        self.assertEqual(self.workspace.browser_launches(), [])

        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "periodic", "window": "w-1"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body.get("url"), f"{base}?focus=periodic&win=w-1")
        requests = wait_until(5, lambda: host.recorded()[count + 1:] or None)
        self.assert_window_request(requests[0], f"{base}?focus=periodic&win=w-1", "periodic", host.secret)

        # Every other tool gets its own size and title through the same path.
        for index, tool in enumerate(TOOLS):
            if tool in ("calculator", "periodic"):
                continue
            before = len(host.recorded())
            status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": tool})
            self.assertEqual(status, 200, f"{tool}: {body}")
            expected = f"{base}?focus={tool}"
            self.assertEqual(body.get("url"), expected)
            requests = wait_until(5, lambda: host.recorded()[before:] or None)
            self.assert_window_request(requests[0], expected, tool, host.secret)

        # Tools that are not on the list and bad window identifiers are
        # refused before a window request is sent.
        before = len(host.recorded())
        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "catalog"})
        self.assertEqual(status, 400, body)
        self.assertEqual(body.get("code"), "invalid_tool")
        self.assertIn("calculator", body.get("error", ""))
        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "solve", "window": "bad id"})
        self.assertEqual(status, 400, body)
        self.assertEqual(body.get("code"), "invalid_window")
        status, body = http_json(port, "POST", "/api/desktop/focus", {})
        self.assertEqual(status, 400, body)
        self.assertEqual(body.get("code"), "missing_tool")
        time.sleep(0.2)
        self.assertEqual(len(host.recorded()), before, "invalid requests must not open windows")

        # A second launch asks the running shell for another focus window.
        second = self.workspace.spawn(
            [str(self.desktop_binary), "--focus", "graph", "--focus-window", "g-1"],
            self.workspace.env(),
        )
        code, stdout, stderr = stop_process(second)
        self.assertEqual(code, 0, f"stdout={stdout} stderr={stderr}")
        self.assertIn("Opened in an app window.", stdout)
        requests = wait_until(5, lambda: host.recorded()[before:] or None)
        self.assert_window_request(requests[0], f"{base}?focus=graph&win=g-1", "graph", host.secret)

        # A dry run prints the focus address without opening anything.
        before = len(host.recorded())
        dry = self.workspace.spawn(
            [str(self.desktop_binary), "--dry-run", "--port", "0", "--no-browser", "--focus", "history"],
            self.workspace.env(),
        )
        code, stdout, stderr = stop_process(dry)
        self.assertEqual(code, 0, f"stdout={stdout} stderr={stderr}")
        self.assertIn("Would open focus: http://127.0.0.1:", stdout)
        self.assertIn("?focus=history", stdout)
        time.sleep(0.2)
        self.assertEqual(len(host.recorded()), before)
        self.assertEqual(self.workspace.browser_launches(), [], "no browser window in default mode")

        code, stdout, stderr = stop_process(process)
        self.assertEqual(code, 0, f"stdout={stdout} stderr={stderr}")
        self.assertIn("Stopped.", stdout)
        wait_until(10, lambda: not (self.workspace.runtime / "desktop-instance.json").exists())
        wait_until(10, lambda: _health_fails(port))

    def test_command_line_service_asks_the_window_host_directly(self) -> None:
        host = MockWindowHost(self.workspace.runtime)
        self.addCleanup(host.close)
        state_dir = self.workspace.root / "state"
        state_dir.mkdir()
        env = self.workspace.env(FORMULARLY_RUNTIME_DIR=str(self.workspace.runtime))
        env.pop("FORMULARLY_DESKTOP_CHANNEL", None)
        process = self.workspace.spawn(
            [
                str(self.service_binary),
                "serve",
                "--port",
                "0",
                "--state-dir",
                str(self.workspace.runtime),
                "--no-browser",
                "--quiet",
            ],
            env,
        )
        state = wait_until(20, lambda: _read_json(self.workspace.runtime / "instance.json") or None)
        port = int(state["port"])
        wait_until(10, lambda: http_json(port, "GET", "/api/health")[0] == 200)

        status, body = http_json(port, "GET", "/api/desktop/status")
        self.assertEqual(status, 200, body)
        self.assertEqual(body.get("desktop"), True)
        self.assertEqual(body.get("windowHost"), True)
        self.assertEqual(body.get("desktopShell"), False)

        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "solve", "window": "w2"})
        self.assertEqual(status, 200, body)
        expected = f"http://127.0.0.1:{port}/?focus=solve&win=w2"
        self.assertEqual(body.get("url"), expected)
        self.assertEqual(body.get("opened"), "app")
        requests = wait_until(5, lambda: host.recorded() or None)
        self.assert_window_request(requests[-1], expected, "solve", host.secret)

        # Without the window host record the service reports that no native
        # window can be opened.
        host.remove_record()
        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "solve"})
        self.assertEqual(status, 503, body)
        self.assertEqual(body.get("code"), "desktop_unavailable")

        code, stdout, stderr = stop_process(process)
        self.assertEqual(code, 0, f"stdout={stdout} stderr={stderr}")

    def test_standalone_service_says_the_desktop_shell_is_not_managing_it(self) -> None:
        state_dir = self.workspace.root / "state"
        state_dir.mkdir()
        env = self.workspace.env()
        env.pop("FORMULARLY_DESKTOP_CHANNEL", None)
        process = self.workspace.spawn(
            [
                str(self.service_binary),
                "serve",
                "--port",
                "0",
                "--state-dir",
                str(state_dir),
                "--no-browser",
                "--quiet",
            ],
            env,
        )
        state = wait_until(20, lambda: _read_json(state_dir / "instance.json") or None)
        port = int(state["port"])
        wait_until(10, lambda: http_json(port, "GET", "/api/health")[0] == 200)

        status, body = http_json(port, "GET", "/api/desktop/status")
        self.assertEqual(status, 200, body)
        self.assertEqual(body.get("desktop"), False)
        self.assertEqual(body.get("tools"), TOOLS)
        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "calculator"})
        self.assertEqual(status, 503, body)
        self.assertEqual(body.get("ok"), False)
        self.assertEqual(body.get("code"), "desktop_unavailable")

        code, stdout, stderr = stop_process(process)
        self.assertEqual(code, 0, f"stdout={stdout} stderr={stderr}")

    def test_missing_desktop_record_is_reported_as_unavailable(self) -> None:
        state_dir = self.workspace.root / "state"
        state_dir.mkdir()
        missing = self.workspace.root / "missing-desktop-instance.json"
        env = self.workspace.env(FORMULARLY_DESKTOP_CHANNEL=str(missing))
        process = self.workspace.spawn(
            [
                str(self.service_binary),
                "serve",
                "--port",
                "0",
                "--state-dir",
                str(state_dir),
                "--no-browser",
                "--quiet",
            ],
            env,
        )
        state = wait_until(20, lambda: _read_json(state_dir / "instance.json") or None)
        port = int(state["port"])
        wait_until(10, lambda: http_json(port, "GET", "/api/health")[0] == 200)

        status, body = http_json(port, "GET", "/api/desktop/status")
        self.assertEqual(status, 200, body)
        self.assertEqual(body.get("desktop"), False)
        status, body = http_json(port, "POST", "/api/desktop/focus", {"tool": "solve"})
        self.assertEqual(status, 503, body)
        self.assertEqual(body.get("code"), "desktop_unavailable")

        code, stdout, stderr = stop_process(process)
        self.assertEqual(code, 0, f"stdout={stdout} stderr={stderr}")


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _health_fails(port: int) -> bool:
    try:
        http_json(port, "GET", "/api/health")
        return False
    except Exception:  # noqa: BLE001 - any connection error means the service stopped
        return True


if __name__ == "__main__":
    unittest.main()
