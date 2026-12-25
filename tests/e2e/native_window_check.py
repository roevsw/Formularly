#!/usr/bin/env python3
"""Black-box checks for Formularly's own application windows on Linux.

The checks start a private virtual display (Xvfb) and D-Bus session when the
caller has no DISPLAY, redirect the browser and xdg-open programs to logging
stand-ins, and drive the built programs:

  * formularly-window hosts a real toplevel X11 window, loads the page from a
    local HTTP server, exposes the injected JavaScript bridge, accepts the
    loopback control protocol (ping, open, open-new, exit) and resizes;
  * formularly-desktop starts the local service in a native window, reuses the
    running window for a second launch with an equation file or link, and
    never invokes the browser stand-in;
  * formularly serve --app-window --open uses the same native window path;
  * when the window host program cannot start, the failure is reported and
    the browser stand-in is not invoked.

All state lives in a temporary directory; no user configuration, data folder
or registration is read or changed.  A machine without the system WebKitGTK
packages can point --sysroot at a directory holding the extracted packages
(usr/lib/x86_64-linux-gnu/pkgconfig, libwebkit2gtk-4.1.so.0, ...); the script
then sets LD_LIBRARY_PATH and redirects the hard-coded xkbcomp, /tmp keymap
and WebKit helper paths with the small C shim in xkb_redirect.c.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
DEFAULT_TITLE = "Formularly Window Check"
BRIDGE_INFO_ACTION = """(function () {
  function report(text) {
    var image = new Image();
    image.src = '/bridge?payload=' + encodeURIComponent(text);
  }
  if (!window.formularlyDesktop) { report(JSON.stringify({missing: true})); return; }
  window.formularlyDesktop.info().then(function (info) {
    report(JSON.stringify(info));
  }).catch(function (error) {
    report(JSON.stringify({error: String(error)}));
  });
})();"""


def page_html(title: str, body: str = "", extra_script: str = "") -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{title}</title></head><body><h1>{title}</h1>{body}"
        f"<script>{extra_script}</script></body></html>"
    )


class MockSite:
    """Local HTTP server recording every request the window loads."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        self.server = None
        self.thread = None

    def start(self) -> str:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # keep the test output quiet
                return

            def do_GET(self):
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query)
                with outer.lock:
                    outer.requests.append({
                        "method": "GET",
                        "path": parsed.path,
                        "query": query,
                        "time": time.monotonic(),
                    })
                if parsed.path == "/":
                    page = page_html(DEFAULT_TITLE, "<p>native window page</p>", BRIDGE_INFO_ACTION)
                    if query.get("openwindow") == ["1"]:
                        page = page_html(
                            DEFAULT_TITLE,
                            "<p>asking the bridge for a second window</p>",
                            BRIDGE_INFO_ACTION + "\nwindow.formularlyDesktop.openWindow('/bridge-child');",
                        )
                    if query.get("settitle") == ["1"]:
                        page = page_html(
                            DEFAULT_TITLE,
                            "<p>asking the bridge for a new title</p>",
                            BRIDGE_INFO_ACTION + "\nwindow.formularlyDesktop.setTitle('Bridge Title Set');",
                        )
                    self._send(200, "text/html; charset=utf-8", page)
                    return
                if parsed.path == "/bridge":
                    self._send(204, "text/plain", "")
                    return
                if parsed.path == "/second":
                    self._send(200, "text/html; charset=utf-8", page_html("Formularly Second Page", "<p>second page</p>"))
                    return
                if parsed.path == "/child":
                    self._send(200, "text/html; charset=utf-8", page_html("Formularly Child Window", "<p>child window</p>"))
                    return
                if parsed.path == "/bridge-child":
                    self._send(200, "text/html; charset=utf-8", page_html("Formularly Bridge Child", "<p>bridge child</p>"))
                    return
                if parsed.path == "/api/health":
                    body = json.dumps({"ok": True, "status": "ok", "product": "Formularly"})
                    self._send(200, "application/json", body)
                    return
                self._send(404, "text/plain; charset=utf-8", "not found")

            def _send(self, code: int, content_type: str, body: str):
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def seen(self, path: str, predicate=None) -> bool:
        with self.lock:
            for item in self.requests:
                if item["path"] == path and (predicate is None or predicate(item)):
                    return True
            return False

    def find(self, path: str) -> list[dict]:
        with self.lock:
            return [item for item in self.requests if item["path"] == path]


def wait_until(predicate, timeout: float, interval: float = 0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = predicate()
        except Exception:
            value = None
        if value:
            return value
        time.sleep(interval)
    try:
        return predicate()
    except Exception:
        return None


def run_capture(command, env=None, cwd=None, timeout=15) -> tuple[int, str, str]:
    """Run a command in its own process group and stop the whole group on timeout."""
    try:
        process = subprocess.Popen(
            [str(item) for item in command],
            env=env,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except Exception as exc:  # pragma: no cover - defensive
        return 127, "", str(exc)
    try:
        out, err = process.communicate(timeout=timeout)
        return process.returncode, out or "", err or ""
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
        try:
            out, err = process.communicate(timeout=5)
        except Exception:
            out, err = "", ""
        return 124, out or "", err or ""


def parse_windows(tree: str) -> list[dict]:
    windows = []
    for line in tree.splitlines():
        match = re.match(r'^\s{5}(0x[0-9a-f]+)\s+"(.*)":\s+\("([^"]*)" "([^"]*)"\)\s+(\d+)x(\d+)\+(-?\d+)\+(-?\d+)', line)
        if match:
            windows.append({
                "id": match.group(1),
                "title": match.group(2),
                "class": match.group(3),
                "instance": match.group(4),
                "width": int(match.group(5)),
                "height": int(match.group(6)),
                "x": int(match.group(7)),
                "y": int(match.group(8)),
            })
    return windows


class Sandbox:
    """Temporary home, runtime, display, D-Bus and fake-program setup."""

    def __init__(self, args, work_dir: Path):
        self.args = args
        self.work = work_dir
        self.prepared = False
        self.children: list[subprocess.Popen] = []
        self.xvfb = None
        self.dbus_pid = None
        self.display = None
        self.base_env: dict[str, str] = {}
        self.fake_log = work_dir / "fake-browser.log"
        self.x11_tmp = work_dir / "x11"
        self.x11_tmp.mkdir(parents=True, exist_ok=True)
        self.fakebin = work_dir / "fakebin"
        self.fakebin.mkdir(parents=True, exist_ok=True)
        self.home = work_dir / "home"
        self.runtime = work_dir / "runtime"
        self.config = work_dir / "config"
        self.data = work_dir / "data"
        self.cache = work_dir / "cache"
        self.tmp = work_dir / "tmp"
        self.xdg_run = work_dir / "xdg-run"
        for directory in (self.home, self.config, self.data, self.cache, self.tmp):
            directory.mkdir(parents=True, exist_ok=True)
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.xdg_run.mkdir(parents=True, exist_ok=True)
        os.chmod(self.xdg_run, 0o700)
        os.chmod(self.runtime, 0o700)

    def prepare(self) -> None:
        if self.prepared:
            return
        self.prepared = True
        self._write_fake_programs()
        self._prepare_paths()
        self.base_env = self._make_env()

    def _write_fake_programs(self) -> None:
        script = (
            "#!/bin/sh\n"
            "{ printf '%s|' \"${0##*/}\"; for arg in \"$@\"; do printf '%s|' \"$arg\"; done; printf '\\n'; } >> \"$QA_FAKE_LOG\"\n"
            "exit 0\n"
        )
        names = [
            "fake-browser", "xdg-open", "chromium", "chromium-browser", "google-chrome",
            "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable", "brave-browser",
            "brave", "firefox",
        ]
        for name in names:
            path = self.fakebin / name
            path.write_text(script, encoding="utf-8")
            os.chmod(path, 0o755)

    def _prepare_paths(self) -> None:
        environment = dict(os.environ)
        # Remove any real Formularly overrides so the test is isolated.
        for key in list(environment):
            if key.startswith("FORMULARLY_"):
                del environment[key]
        for key in ("DBUS_SESSION_BUS_ADDRESS", "LD_PRELOAD", "WAYLAND_DISPLAY", "DISPLAY"):
            environment.pop(key, None)
        environment.update({
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_CACHE_HOME": str(self.cache),
            "XDG_RUNTIME_DIR": str(self.xdg_run),
            "TMPDIR": str(self.tmp),
            "FORMULARLY_CONFIG_DIR": str(self.config / "formularly"),
            "FORMULARLY_RUNTIME_DIR": str(self.runtime),
            "FORMULARLY_DATA_DIR": str(self.data / "formularly"),
            "FORMULARLY_BROWSER": str(self.fakebin / "fake-browser"),
            "QA_FAKE_LOG": str(self.fake_log),
            "FORMULARLY_WINDOW_NO_DIALOG": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        path_parts = [str(self.fakebin), environment.get("PATH", "/usr/bin:/bin")]
        sysroot = Path(self.args.sysroot).resolve() if self.args.sysroot else None
        if sysroot is not None:
            environment["FORMULARLY_QA_SYSROOT"] = str(sysroot)
            lib_dirs = [sysroot / "usr" / "lib" / "x86_64-linux-gnu", sysroot / "lib" / "x86_64-linux-gnu"]
            existing = environment.get("LD_LIBRARY_PATH", "")
            environment["LD_LIBRARY_PATH"] = ":".join([str(p) for p in lib_dirs if p.exists()] + ([existing] if existing else []))
            path_parts.insert(1, str(sysroot / "usr" / "bin"))
            environment["QA_XKBCOMP"] = str(sysroot / "usr" / "bin" / "xkbcomp")
            environment["QA_TMPDIR"] = str(self.x11_tmp)
            webkit_root = sysroot / "usr" / "lib" / "x86_64-linux-gnu" / "webkit2gtk-4.1"
            if webkit_root.exists():
                environment["QA_WEBKIT_ROOT"] = str(webkit_root)
            shim_source = Path(self.args.shim_source).resolve() if self.args.shim_source else HERE / "headless_redirect.c"
            if not shim_source.exists():
                shim_source = HERE / "xkb_redirect.c"
            shim = self.work / "headless_redirect.so"
            if shim_source.exists():
                cc = "/usr/bin/cc" if Path("/usr/bin/cc").exists() else (shutil.which("cc") or "cc")
                code, _, err = run_capture([cc, "-shared", "-fPIC", "-w", "-o", str(shim), str(shim_source), "-ldl"], timeout=30)
                if code == 0 and shim.exists():
                    environment["LD_PRELOAD"] = str(shim)
                else:
                    print(f"warning: could not build headless redirect shim: {err.strip()}", file=sys.stderr)
            environment["WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS"] = "1"
            environment["WEBKIT_DISABLE_COMPOSITING_MODE"] = "1"
            environment["WEBKIT_DISABLE_DMABUF_RENDERER"] = "1"
            environment["LIBGL_ALWAYS_SOFTWARE"] = "1"
            environment["GDK_BACKEND"] = "x11"
            dri = sysroot / "usr" / "lib" / "x86_64-linux-gnu" / "dri"
            if dri.exists():
                environment["LIBGL_DRIVERS_PATH"] = str(dri)
            environment["MESA_LOADER_DRIVER_OVERRIDE"] = "swrast"
            mesa = sysroot / "usr" / "lib" / "x86_64-linux-gnu" / "libEGL_mesa.so.0"
            if mesa.exists():
                vendor = self.work / "egl_mesa.json"
                vendor.write_text(json.dumps({
                    "file_format_version": "1.0.0",
                    "ICD": {"library_path": str(mesa), "api_version": "1.5"},
                }), encoding="utf-8")
                environment["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(vendor)
        environment["PATH"] = ":".join(path_parts)
        self.clean_env = environment

    def _make_env(self) -> dict[str, str]:
        return dict(self.clean_env)

    def start_display(self) -> bool:
        if not self.args.xvfb and os.environ.get("DISPLAY"):
            probe = subprocess.run(["xwininfo", "-root"], env={**self.clean_env, "DISPLAY": os.environ["DISPLAY"]},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if probe.returncode == 0:
                self.display = os.environ["DISPLAY"]
                self.clean_env["DISPLAY"] = self.display
                return True
        xvfb = self.args.xvfb
        if not xvfb:
            xvfb = shutil.which("Xvfb")
        if not xvfb and self.args.sysroot:
            candidate = Path(self.args.sysroot).resolve() / "usr" / "bin" / "Xvfb"
            if candidate.exists():
                xvfb = str(candidate)
        if not xvfb or not Path(xvfb).exists():
            return False
        xkbdir = None
        if self.args.sysroot:
            candidate = Path(self.args.sysroot).resolve() / "usr" / "share" / "X11" / "xkb"
            if candidate.exists():
                xkbdir = str(candidate)
        for attempt in range(20):
            number = 200 + random.randrange(0, 3000)
            log_path = self.work / f"xvfb-{number}.log"
            command = [str(xvfb), f":{number}", "-screen", "0", "1440x960x24", "-nolisten", "tcp"]
            if xkbdir:
                command += ["-xkbdir", xkbdir]
            env = dict(self.clean_env)
            env["QA_TMPDIR"] = str(self.x11_tmp)
            log_file = open(log_path, "wb")
            process = subprocess.Popen(command, env=env, stdout=log_file, stderr=log_file)
            display = f":{number}"
            probe_env = dict(self.clean_env)
            probe_env["DISPLAY"] = display
            ready = wait_until(
                lambda: subprocess.run(["xwininfo", "-root"], env=probe_env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0,
                timeout=6.0,
                interval=0.1,
            )
            log_file.close()
            if ready:
                self.xvfb = process
                self.display = display
                self.clean_env["DISPLAY"] = display
                return True
            try:
                process.terminate()
                process.wait(timeout=2)
            except Exception:
                process.kill()
        return False

    def start_dbus(self) -> None:
        daemon = shutil.which("dbus-daemon")
        if not daemon:
            return
        try:
            result = subprocess.run(
                [daemon, "--session", "--fork", "--print-address=1", "--print-pid=1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=10,
                env=self.clean_env,
            )
        except Exception:
            return
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if result.returncode == 0 and len(lines) >= 2:
            self.clean_env["DBUS_SESSION_BUS_ADDRESS"] = lines[0]
            self.dbus_pid = int(lines[1]) if lines[1].isdigit() else None

    def env(self, **extra) -> dict[str, str]:
        environment = dict(self.clean_env)
        environment.update(extra)
        return environment

    def cleanup(self) -> None:
        # Stop any window host left in the private work tree first.
        for record_path in self.work.glob("**/window-host.json"):
            try:
                record = json.loads(record_path.read_text(encoding="utf-8"))
                request = {"action": "exit", "secret": record.get("secret")}
                with socket.create_connection(("127.0.0.1", int(record["port"])), timeout=2) as sock:
                    sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
                    sock.recv(1024)
            except Exception:
                pass
        for process in self.children:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except Exception:
                    try:
                        process.terminate()
                    except Exception:
                        pass
                try:
                    process.wait(timeout=3)
                except Exception:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except Exception:
                        try:
                            process.kill()
                        except Exception:
                            pass
        if self.dbus_pid:
            try:
                os.kill(self.dbus_pid, signal.SIGTERM)
            except Exception:
                pass
        if self.xvfb is not None and self.xvfb.poll() is None:
            try:
                self.xvfb.terminate()
                self.xvfb.wait(timeout=3)
            except Exception:
                try:
                    self.xvfb.kill()
                except Exception:
                    pass


class Report:
    def __init__(self, verbose: bool = False):
        self.results: list[dict] = []
        self.verbose = verbose

    def add(self, name: str, ok: bool, detail: str, evidence: dict | None = None) -> bool:
        entry = {"name": name, "ok": bool(ok), "detail": detail}
        if evidence:
            entry["evidence"] = evidence
        self.results.append(entry)
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {name}: {detail}")
        if self.verbose and evidence:
            print(json.dumps(evidence, indent=2, default=str))
        return bool(ok)

    def skip(self, name: str, detail: str) -> None:
        self.results.append({"name": name, "ok": True, "skipped": True, "detail": detail})
        print(f"[SKIP] {name}: {detail}")

    def failed(self) -> bool:
        return any((not item["ok"]) and not item.get("skipped") for item in self.results)


def find_programs(args) -> dict[str, Path | None]:
    repo = Path(args.repo).resolve()
    binary_dir = Path(args.binary_dir).resolve() if args.binary_dir else None
    if binary_dir is None:
        for candidate in (repo / "target" / "release", repo / "native" / "target" / "release",
                          repo / "target" / "debug", repo / "native" / "target" / "debug"):
            if (candidate / "formularly").exists() or (candidate / "formularly-window").exists():
                binary_dir = candidate
                break
    if binary_dir is None:
        binary_dir = repo / "target" / "release"
    programs = {
        "formularly": Path(args.formularly).resolve() if args.formularly else binary_dir / "formularly",
        "desktop": Path(args.desktop).resolve() if args.desktop else binary_dir / "formularly-desktop",
        "window": Path(args.window_binary).resolve() if args.window_binary else binary_dir / "formularly-window",
    }
    return {name: (path if path.exists() else None) for name, path in programs.items()}


def x11_windows(sandbox: Sandbox) -> list[dict]:
    code, out, _ = run_capture(["xwininfo", "-root", "-tree"], env=sandbox.env(), timeout=5)
    if code != 0:
        return []
    return parse_windows(out)


def app_windows(sandbox: Sandbox) -> list[dict]:
    """Root toplevels that are application windows (ignore tao's 10x10 helper)."""
    return [w for w in x11_windows(sandbox) if w["width"] > 32 or w["height"] > 32]


def wait_windows(sandbox: Sandbox, predicate, timeout: float = 20.0) -> list[dict]:
    result = wait_until(lambda: [w for w in app_windows(sandbox) if predicate(w)], timeout=timeout, interval=0.2)
    return result or []


def control_request(sandbox: Sandbox, runtime: Path, payload: dict, timeout: float = 5.0) -> dict:
    record_path = runtime / "window-host.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    request = dict(payload)
    request["secret"] = record["secret"]
    with socket.create_connection(("127.0.0.1", int(record["port"])), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
        data = b""
        while b"\n" not in data and len(data) < 131072:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    lines = data.decode("utf-8", "replace").splitlines()
    if not lines:
        return {}
    return json.loads(lines[0])


def fake_log_lines(sandbox: Sandbox) -> list[str]:
    if not sandbox.fake_log.exists():
        return []
    return [line for line in sandbox.fake_log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]


def stop_hosts(root: Path) -> None:
    """Ask every window host recorded under root to exit, then wait briefly."""
    for record_path in list(root.glob("**/window-host.json")):
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
            request = {"action": "exit", "secret": record.get("secret")}
            with socket.create_connection(("127.0.0.1", int(record["port"])), timeout=2) as sock:
                sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
                sock.recv(1024)
        except Exception:
            try:
                pid = int(json.loads(record_path.read_text(encoding="utf-8")).get("pid", 0))
                if pid > 0:
                    os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
    wait_until(lambda: not any(root.glob("**/window-host.json")), timeout=4)


def check_window_host(sandbox: Sandbox, programs: dict, report: Report) -> None:
    window_program = programs.get("window")
    if not window_program:
        report.add("window_host.direct", False, "the formularly-window program is not built")
        return
    site = MockSite()
    base = site.start()
    runtime = sandbox.work / "host-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime, 0o700)
    process = None
    try:
        process = subprocess.Popen(
            [str(window_program), "--state-dir", str(runtime), "--url", base + "/",
             "--title", DEFAULT_TITLE, "--width", "1100", "--height", "720"],
            env=sandbox.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        )
        sandbox.children.append(process)
        record_path = runtime / "window-host.json"
        record_ready = wait_until(lambda: record_path.exists() and json.loads(record_path.read_text(encoding="utf-8")).get("port"), timeout=25)
        record = json.loads(record_path.read_text(encoding="utf-8")) if record_ready else {}
        report.add("window_host.record", bool(record_ready), f"window host record: {record_path.name}" if record_ready else "window-host.json was not written",
                   {"record": record})
        page_seen = wait_until(lambda: site.seen("/"), timeout=25)
        report.add("window_host.loads_page", bool(page_seen), "the web view requested / from the local server" if page_seen else "no request for / arrived",
                   {"requests": [r["path"] for r in site.requests[:10]]})
        windows = wait_windows(sandbox, lambda w: "formularly" in w["title"].lower() or w["title"] == DEFAULT_TITLE, timeout=25)
        report.add("window_host.toplevel", bool(windows),
                   f"X11 toplevel window(s): {[(w['title'], w['width'], w['height']) for w in windows]}" if windows else "no matching X11 toplevel window",
                   {"windows": x11_windows(sandbox)})
        bridge_items = wait_until(lambda: site.find("/bridge") or None, timeout=15) or []
        info_payload = {}
        for item in bridge_items:
            payload = item["query"].get("payload", [""])[0]
            try:
                info_payload = json.loads(payload)
                break
            except Exception:
                continue
        bridge_ok = bool(info_payload.get("ok")) and info_payload.get("host") == "native"
        report.add("window_host.js_bridge_info", bridge_ok,
                   f"window.formularlyDesktop.info() answered: {info_payload}" if bridge_ok else f"inspect bridge response: {info_payload or 'none'}",
                   {"bridge": [r["query"] for r in bridge_items]})
        log_lines = fake_log_lines(sandbox)
        report.add("window_host.no_browser", not log_lines, "no browser or xdg-open stand-in was invoked" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")

        if record_ready:
            ping = control_request(sandbox, runtime, {"action": "ping"})
            report.add("window_host.control_ping", bool(ping.get("ok")) and ping.get("opened") == "pong", f"ping reply: {ping}")
            opened = control_request(sandbox, runtime, {"action": "open", "url": "/second"})
            second_seen = wait_until(lambda: site.seen("/second"), timeout=15)
            report.add("window_host.control_open_reuses", bool(opened.get("ok")) and bool(second_seen),
                       f"open reply: {opened}; /second requested: {bool(second_seen)}")
            windows_after_open = app_windows(sandbox)
            report.add("window_host.control_open_single", len(windows_after_open) == 1,
                       f"toplevel count after open: {len(windows_after_open)}", {"windows": windows_after_open})
            new_reply = control_request(sandbox, runtime, {"action": "open-new", "url": "/child"})
            child_seen = wait_until(lambda: site.seen("/child"), timeout=15)
            windows_two = wait_windows(sandbox, lambda w: "child" in w["title"].lower() or "second" in w["title"].lower() or "formularly" in w["title"].lower(), timeout=15)
            report.add("window_host.control_open_new", bool(new_reply.get("ok")) and bool(child_seen) and len(app_windows(sandbox)) >= 2,
                       f"open-new reply: {new_reply}; /child requested: {bool(child_seen)}; windows: {len(app_windows(sandbox))}",
                       {"windows": app_windows(sandbox)})
            # A page can ask the injected bridge for another native window.
            control_request(sandbox, runtime, {"action": "open", "url": "/?openwindow=1"})
            bridge_child_seen = wait_until(lambda: site.seen("/bridge-child"), timeout=15)
            report.add("window_host.js_bridge_open_window", bool(bridge_child_seen),
                       "window.formularlyDesktop.openWindow() created a native window that loaded /bridge-child" if bridge_child_seen else "/bridge-child was not requested",
                       {"windows": x11_windows(sandbox)})
            # Resize an existing window through the X server.
            xdotool = shutil.which("xdotool") or (str(Path(sandbox.args.sysroot).resolve() / "usr" / "bin" / "xdotool") if sandbox.args.sysroot and (Path(sandbox.args.sysroot).resolve() / "usr" / "bin" / "xdotool").exists() else None)
            windows_now = [w for w in app_windows(sandbox) if w["title"] != "formularly-window"]
            if xdotool and windows_now:
                target = windows_now[0]
                run_capture([xdotool, "windowsize", target["id"], "1180", "760"], env=sandbox.env(), timeout=5)
                resized = wait_until(lambda: any(abs(w["width"] - 1180) <= 20 and abs(w["height"] - 760) <= 20 for w in x11_windows(sandbox) if w["id"] == target["id"]), timeout=5)
                report.add("window_host.resizable", bool(resized), f"resized window {target['id']} to 1180x760" if resized else f"could not resize window {target['id']}",
                           {"before": target, "after": [w for w in x11_windows(sandbox) if w["id"] == target["id"]]})
            else:
                report.skip("window_host.resizable", "xdotool or a matching window was unavailable")
            exit_reply = control_request(sandbox, runtime, {"action": "exit"})
            exited = wait_until(lambda: process.poll() is not None, timeout=10)
            report.add("window_host.control_exit", bool(exited) and (not exit_reply or bool(exit_reply.get("ok"))),
                       f"exit reply: {exit_reply or 'connection closed'}; process exit code: {process.poll() if exited else 'still running'}")
    finally:
        if process is not None and process.poll() is None:
            terminate_process(process)
        stop_hosts(runtime)
        site.stop()


def read_instance_url(sandbox: Sandbox, timeout: float = 30.0) -> str:
    path = sandbox.runtime / "instance.json"
    ready = wait_until(lambda: path.exists() and json.loads(path.read_text(encoding="utf-8")).get("port"), timeout=timeout)
    if not ready:
        return ""
    record = json.loads(path.read_text(encoding="utf-8"))
    scheme = record.get("scheme") or "http"
    host = record.get("host") or "127.0.0.1"
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"{scheme}://{host}:{record.get('port')}/"


def health_ok(url: str, timeout: float = 5.0) -> bool:
    try:
        health_req = urllib.request.Request(url.rstrip("/") + "/api/health", headers={"X-Formularly-Client": "local"})
        with urllib.request.urlopen(health_req, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def write_equation(path: Path, title: str) -> None:
    path.write_text(json.dumps({
        "ast": {"type": "math", "children": [{"type": "identifier", "name": "x"}]},
        "latex": "x",
        "title": title,
    }), encoding="utf-8")


def terminate_process(process: subprocess.Popen, timeout: float = 8.0) -> int | None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except Exception:
            process.terminate()
        try:
            process.wait(timeout=timeout)
        except Exception:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except Exception:
                process.kill()
            try:
                process.wait(timeout=3)
            except Exception:
                pass
    return process.poll()


def check_desktop(sandbox: Sandbox, programs: dict, report: Report) -> None:
    desktop = programs.get("desktop")
    formularly = programs.get("formularly")
    window = programs.get("window")
    if not desktop or not formularly:
        report.add("desktop.native_window", False, "formularly-desktop or formularly is not built")
        return
    if not window:
        report.add("desktop.native_window", False, "formularly-window is not built")
        return
    # Each scenario gets a fresh sandbox runtime so records do not overlap.
    runtime = sandbox.work / "desktop-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime, 0o700)
    env = sandbox.env(
        FORMULARLY_RUNTIME_DIR=str(runtime),
        FORMULARLY_APP_DIR=str(Path(sandbox.args.repo).resolve() / "app"),
        FORMULARLY_WINDOW_BINARY=str(window),
    )
    process = subprocess.Popen(
        [str(desktop), "--port", "0", "--server-bin", str(formularly)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
    )
    sandbox.children.append(process)
    try:
        url = read_instance_url_from(runtime, timeout=35)
        windows = wait_windows(sandbox, lambda w: "formularly" in w["title"].lower(), timeout=35)
        report.add("desktop.native_window", bool(windows),
                   f"desktop opened X11 window(s): {[(w['title'], w['width'], w['height']) for w in windows]}" if windows else "desktop did not open an X11 window",
                   {"windows": x11_windows(sandbox), "stderr": snippet(process)})
        report.add("desktop.local_service", bool(url) and health_ok(url),
                   f"local service answers /api/health at {url}" if url and health_ok(url) else f"no healthy service (url={url!r})")
        log_lines = fake_log_lines(sandbox)
        report.add("desktop.no_browser", not log_lines, "the browser stand-in was not invoked" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")
        host_record = runtime / "window-host.json"
        host_pid = None
        if host_record.exists():
            try:
                host_pid = json.loads(host_record.read_text(encoding="utf-8")).get("pid")
            except Exception:
                pass
        instance_before = (runtime / "instance.json").read_text(encoding="utf-8") if (runtime / "instance.json").exists() else ""
        windows_before = len(app_windows(sandbox))
        # Second launch with an equation file forwards to the running window.
        equation = sandbox.work / "forwarded equation.eqe"
        write_equation(equation, "Forwarded equation")
        code2, out2, err2 = run_capture(
            [str(desktop), "--server-bin", str(formularly), "--open-file", str(equation)],
            env=env, timeout=25,
        )
        still_running = process.poll() is None
        instance_after = (runtime / "instance.json").read_text(encoding="utf-8") if (runtime / "instance.json").exists() else ""
        windows_after = len(app_windows(sandbox))
        forward_ok = code2 == 0 and still_running and instance_before == instance_after and windows_after == windows_before
        report.add("desktop.single_instance_open_file", forward_ok,
                   f"second launch exited {code2} (out={out2.strip()!r} err={err2.strip()!r}); running={still_running}; windows {windows_before}->{windows_after}",
                   {"instance_unchanged": instance_before == instance_after, "host_pid": host_pid})
        log_lines = fake_log_lines(sandbox)
        report.add("desktop.no_browser_after_forward", not log_lines, "no browser stand-in during the forwarded launch" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")
        # A formularly:// link forwarded in the same way.
        code3, out3, err3 = run_capture(
            [str(desktop), "--server-bin", str(formularly), "--open-url", "formularly://equation/eq_WINDOWCHECK"],
            env=env, timeout=25,
        )
        report.add("desktop.single_instance_open_url", code3 == 0 and process.poll() is None,
                   f"link launch exited {code3} (out={out3.strip()!r} err={err3.strip()!r})")
        terminate_process(process)
        host_stopped = wait_until(lambda: process.poll() is not None and not (runtime / "window-host.json").exists(), timeout=10)
        windows_gone = wait_until(lambda: not any("formularly" in w["title"].lower() for w in app_windows(sandbox)), timeout=10)
        report.add("desktop.close_cleanup", bool(host_stopped) and bool(windows_gone),
                   f"window host stopped and windows closed (record gone={host_stopped}, windows gone={windows_gone})")
    finally:
        if process.poll() is None:
            terminate_process(process)
        stop_hosts(runtime)

    # Closing the last native window ends the desktop process and its service.
    close_runtime = sandbox.work / "desktop-close-runtime"
    close_runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(close_runtime, 0o700)
    close_env = sandbox.env(
        FORMULARLY_RUNTIME_DIR=str(close_runtime),
        FORMULARLY_APP_DIR=str(Path(sandbox.args.repo).resolve() / "app"),
        FORMULARLY_WINDOW_BINARY=str(window),
    )
    second_out = open(sandbox.work / "desktop-close.out", "w", encoding="utf-8")
    second_err = open(sandbox.work / "desktop-close.err", "w", encoding="utf-8")
    second = subprocess.Popen(
        [str(desktop), "--port", "0", "--server-bin", str(formularly)],
        env=close_env, stdout=second_out, stderr=second_err, text=True,
        start_new_session=True,
    )
    sandbox.children.append(second)
    try:
        opened = wait_windows(sandbox, lambda w: "formularly" in w["title"].lower(), timeout=30)
        record_ready = wait_until(lambda: (close_runtime / "window-host.json").exists(), timeout=10)
        if opened and record_ready:
            control_request(sandbox, close_runtime, {"action": "exit"})
        exited = wait_until(lambda: second.poll() is not None, timeout=15)
        second_out.flush()
        second_err.flush()
        out_text = (sandbox.work / "desktop-close.out").read_text(encoding="utf-8", errors="replace").strip()
        err_text = (sandbox.work / "desktop-close.err").read_text(encoding="utf-8", errors="replace").strip()
        report.add("desktop.window_close_exits", bool(opened) and bool(record_ready) and bool(exited) and second.poll() == 0,
                   f"after the window host closed its window, desktop exited with code {second.poll() if exited else 'still running'}; out={out_text[-200:]!r} err={err_text[-200:]!r}")
        report.add("desktop.window_close_cleanup",
                   not (close_runtime / "window-host.json").exists() and not any("formularly" in w["title"].lower() for w in app_windows(sandbox)),
                   "window host record and toplevel window are gone after closing (record exists=" + str((close_runtime / "window-host.json").exists()) + ")")
    finally:
        if second.poll() is None:
            terminate_process(second)
        stop_hosts(close_runtime)
        second_out.close()
        second_err.close()


def read_instance_url_from(runtime: Path, timeout: float = 30.0) -> str:
    path = runtime / "instance.json"
    ready = wait_until(lambda: path.exists() and json.loads(path.read_text(encoding="utf-8")).get("port"), timeout=timeout)
    if not ready:
        return ""
    record = json.loads(path.read_text(encoding="utf-8"))
    scheme = record.get("scheme") or "http"
    host = record.get("host") or "127.0.0.1"
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"{scheme}://{host}:{record.get('port')}/"


def snippet(process: subprocess.Popen) -> str:
    return ""


def check_serve(sandbox: Sandbox, programs: dict, report: Report) -> None:
    formularly = programs.get("formularly")
    window = programs.get("window")
    if not formularly or not window:
        report.add("serve.app_window", False, "formularly or formularly-window is not built")
        return
    runtime = sandbox.work / "serve-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime, 0o700)
    env = sandbox.env(
        FORMULARLY_RUNTIME_DIR=str(runtime),
        FORMULARLY_APP_DIR=str(Path(sandbox.args.repo).resolve() / "app"),
        FORMULARLY_WINDOW_BINARY=str(window),
    )
    process = subprocess.Popen(
        [str(formularly), "serve", "--port", "0", "--app-window", "--open"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
    )
    sandbox.children.append(process)
    try:
        url = read_instance_url_from(runtime, timeout=30)
        windows = wait_windows(sandbox, lambda w: "formularly" in w["title"].lower(), timeout=30)
        report.add("serve.app_window", bool(windows),
                   f"serve --app-window opened X11 window(s): {[(w['title'], w['width'], w['height']) for w in windows]}" if windows else "serve --app-window did not open an X11 window",
                   {"windows": x11_windows(sandbox)})
        report.add("serve.healthy", bool(url) and health_ok(url), f"local service answers /api/health at {url}" if url and health_ok(url) else f"no healthy service (url={url!r})")
        log_lines = fake_log_lines(sandbox)
        report.add("serve.no_browser", not log_lines, "no browser stand-in was invoked" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")
        terminate_process(process)
        wait_until(lambda: not (runtime / "window-host.json").exists(), timeout=10)
    finally:
        if process.poll() is None:
            terminate_process(process)
        stop_hosts(runtime)



def check_cli_open(sandbox: Sandbox, programs: dict, report: Report) -> None:
    formularly = programs.get("formularly")
    window = programs.get("window")
    if not formularly or not window:
        report.add("cli_open.native_window", False, "formularly or formularly-window is not built")
        return
    runtime = sandbox.work / "open-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime, 0o700)
    env = sandbox.env(
        FORMULARLY_RUNTIME_DIR=str(runtime),
        FORMULARLY_WINDOW_BINARY=str(window),
        FORMULARLY_APP_DIR=str(Path(sandbox.args.repo).resolve() / "app"),
    )
    equation = sandbox.work / "opened by cli.eqe"
    write_equation(equation, "Opened by command line")
    code, out, err = run_capture(
        [str(formularly), "open", str(equation), "--port", "0", "--state-dir", str(runtime)],
        env=env, timeout=30,
    )
    report.add("cli_open.command", code == 0 and "Formularly: opened http" in out,
               f"formularly open exits {code}: {out.strip()!r} {err.strip()!r}")
    url = read_instance_url_from(runtime, timeout=20)
    report.add("cli_open.healthy", bool(url) and health_ok(url), f"started service answers /api/health at {url}" if url and health_ok(url) else f"no healthy service (url={url!r})")
    windows = wait_windows(sandbox, lambda w: "formularly" in w["title"].lower(), timeout=25)
    report.add("cli_open.native_window", bool(windows),
               f"opened X11 window(s): {[(w['title'], w['width'], w['height']) for w in windows]}" if windows else "no X11 window appeared")
    log_lines = fake_log_lines(sandbox)
    report.add("cli_open.no_browser", not log_lines, "no browser stand-in was invoked" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")
    base_count = len(app_windows(sandbox))
    equation2 = sandbox.work / "second cli equation.eqe"
    write_equation(equation2, "Second window equation")
    code2, out2, err2 = run_capture(
        [str(formularly), "open", str(equation2), "--mode", "window", "--state-dir", str(runtime)],
        env=env, timeout=25,
    )
    grew = wait_until(lambda: len(app_windows(sandbox)) >= base_count + 1, timeout=12)
    report.add("cli_open.mode_window_new_window", code2 == 0 and bool(grew) and len(app_windows(sandbox)) == base_count + 1,
               f"second open exits {code2}: {out2.strip()!r}; windows {base_count}->{len(app_windows(sandbox))}")
    equation3 = sandbox.work / "third cli equation.eqe"
    write_equation(equation3, "Reused window equation")
    code3, out3, err3 = run_capture(
        [str(formularly), "open", str(equation3), "--state-dir", str(runtime)],
        env=env, timeout=25,
    )
    report.add("cli_open.panel_reuses_window", code3 == 0 and len(app_windows(sandbox)) == base_count + 1,
               f"third open exits {code3}: {out3.strip()!r}; windows still {len(app_windows(sandbox))}")
    # The first open started the local service, so closing the window host stops it.
    stop_hosts(runtime)
    stopped = wait_until(lambda: not (runtime / "window-host.json").exists() and not health_ok(url, timeout=1), timeout=12)
    report.add("cli_open.close_stops_service", bool(stopped), "closing the window host stopped the service started for it" if stopped else "service or record remained after the window host exited")
    log_lines = fake_log_lines(sandbox)
    report.add("cli_open.no_browser_after", not log_lines, "no browser stand-in was invoked during the session" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")


def check_failure_path(sandbox: Sandbox, programs: dict, report: Report) -> None:
    desktop = programs.get("desktop")
    formularly = programs.get("formularly")
    if not desktop or not formularly:
        report.skip("failure.no_browser_fallback", "formularly-desktop or formularly is not built")
        return
    runtime = sandbox.work / "failure-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime, 0o700)
    env = sandbox.env(
        FORMULARLY_RUNTIME_DIR=str(runtime),
        FORMULARLY_WINDOW_BINARY=str(sandbox.work / "missing-formularly-window"),
        FORMULARLY_WINDOW_NO_DIALOG="1",
    )
    process = subprocess.Popen(
        [str(desktop), "--port", "0", "--server-bin", str(formularly)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
    )
    sandbox.children.append(process)
    kept_running = False
    try:
        try:
            out, err = process.communicate(timeout=12)
            code = process.returncode
        except subprocess.TimeoutExpired:
            kept_running = True
            terminate_process(process, timeout=5)
            try:
                out, err = process.communicate(timeout=5)
            except Exception:
                out, err = "", ""
            code = process.returncode
    finally:
        if process.poll() is None:
            terminate_process(process)
        stop_hosts(runtime)
    text = ((out or "") + "\n" + (err or "")).strip()
    log_lines = fake_log_lines(sandbox)
    explicit = any(word in text.lower() for word in ("window", "webkit", "formularly-window"))
    report.add("failure.explicit_message", explicit,
               f"message: {text[-400:]!r}" if text else "no message")
    report.add("failure.exits", (not kept_running) and code not in (0, 124),
               f"launcher exited with code {code}" if (not kept_running) else "launcher kept running after reporting the window error")
    report.add("failure.no_browser_fallback", not log_lines,
               "browser stand-in was not invoked when the window host was unavailable" if not log_lines else f"browser stand-in invoked: {log_lines[:3]}")


def run_checks(args) -> Report:
    report = Report(args.verbose)
    repo = Path(args.repo).resolve()
    if not (repo / "Cargo.toml").exists():
        report.add("repository", False, f"{repo} is not a Formularly checkout")
        return report
    programs = find_programs(args)
    print("programs:", {name: (str(path) if path else None) for name, path in programs.items()})
    work_root = Path(args.work_dir).resolve() if args.work_dir else None
    if work_root:
        work_root.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="formularly-window-check-", dir=str(work_root) if work_root else None))
    sandbox = Sandbox(args, work_dir)
    try:
        sandbox.prepare()
        if not sandbox.start_display():
            report.add("display", False, "no working X display or Xvfb was found (pass --sysroot or --xvfb)")
            return report
        report.add("display", True, f"using X display {sandbox.display}")
        sandbox.start_dbus()
        if args.only in (None, "host"):
            check_window_host(sandbox, programs, report)
        if args.only in (None, "desktop"):
            check_desktop(sandbox, programs, report)
        if args.only in (None, "serve"):
            check_serve(sandbox, programs, report)
        if args.only in (None, "open"):
            check_cli_open(sandbox, programs, report)
        if args.only in (None, "failure"):
            check_failure_path(sandbox, programs, report)
    finally:
        sandbox.cleanup()
        if not args.keep:
            shutil.rmtree(work_dir, ignore_errors=True)
        else:
            print(f"work directory kept: {work_dir}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parent.parent if (HERE.parent.parent / "Cargo.toml").exists() else Path.cwd()))
    parser.add_argument("--binary-dir")
    parser.add_argument("--formularly")
    parser.add_argument("--desktop")
    parser.add_argument("--window-binary")
    parser.add_argument("--xvfb")
    parser.add_argument("--sysroot")
    parser.add_argument("--shim-source")
    parser.add_argument("--work-dir")
    parser.add_argument("--only", choices=["host", "desktop", "serve", "open", "failure"])
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json")
    args = parser.parse_args()
    report = run_checks(args)
    if args.json:
        Path(args.json).write_text(json.dumps(report.results, indent=2, default=str), encoding="utf-8")
    return 1 if report.failed() else 0


if __name__ == "__main__":
    sys.exit(main())
