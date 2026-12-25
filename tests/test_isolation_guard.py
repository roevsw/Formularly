"""Regression checks for test isolation and the real-profile guard."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
E2E_DIR = TESTS_DIR / "e2e"
for folder in (ROOT, TESTS_DIR, E2E_DIR):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from isolation_support import (  # noqa: E402
    IsolatedProfile,
    RealProfileGuard,
    assert_isolated_env,
    isolated_profile,
)
import server_support  # noqa: E402


def _node_executable() -> str | None:
    candidates = [os.environ.get("FORMULARLY_NODE"), shutil.which("node")]
    home = Path(os.environ.get("HOME") or Path.home())
    candidates.append(str(home / ".local" / "node" / "bin" / "node"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def _native_binary() -> Path | None:
    try:
        return server_support.find_native_binary(ROOT)
    except RuntimeError:
        return None


def _sentinel_layout(base: Path) -> tuple[dict[str, str], dict[Path, str]]:
    """A fake per-user profile with sentinel files at every known location."""
    layout = {
        "HOME": base / "home",
        "USERPROFILE": base / "home",
        "LOCALAPPDATA": base / "local",
        "APPDATA": base / "roaming",
        "XDG_CONFIG_HOME": base / "xdg-config",
        "XDG_DATA_HOME": base / "xdg-data",
        "XDG_CACHE_HOME": base / "xdg-cache",
        "XDG_STATE_HOME": base / "xdg-state",
        "XDG_RUNTIME_DIR": base / "xdg-runtime",
        "TMPDIR": base / "system-tmp",
        "TEMP": base / "system-tmp",
        "TMP": base / "system-tmp",
        "FORMULARLY_HOME": base / "formularly-home",
        "FORMULARLY_CONFIG_DIR": base / "config",
        "FORMULARLY_DATA_DIR": base / "data",
        "FORMULARLY_CACHE_DIR": base / "cache",
        "FORMULARLY_LOG_DIR": base / "logs",
        "FORMULARLY_TEMP_DIR": base / "tmp",
        "FORMULARLY_TLS_DIR": base / "tls",
        "FORMULARLY_RUNTIME_DIR": base / "runtime",
    }
    for value in set(layout.values()):
        value.mkdir(parents=True, exist_ok=True)
    home = layout["HOME"]
    folders = [
        layout["LOCALAPPDATA"] / "Formularly" / "runtime",
        layout["APPDATA"] / "Formularly",
        home / "AppData" / "Local" / "Formularly",
        home / "AppData" / "Roaming" / "Formularly",
        home / "Library" / "Application Support" / "Formularly",
        home / "Library" / "Caches" / "Formularly",
        home / "Library" / "Logs" / "Formularly",
        home / ".config" / "formularly",
        home / ".local" / "share" / "formularly",
        home / ".cache" / "formularly",
        home / ".local" / "state" / "formularly",
        layout["XDG_CONFIG_HOME"] / "formularly",
        layout["XDG_DATA_HOME"] / "formularly",
        layout["XDG_CACHE_HOME"] / "formularly",
        layout["XDG_STATE_HOME"] / "formularly",
        layout["XDG_RUNTIME_DIR"] / "formularly",
        layout["FORMULARLY_HOME"],
        layout["FORMULARLY_CONFIG_DIR"],
        layout["FORMULARLY_DATA_DIR"],
        layout["FORMULARLY_CACHE_DIR"],
        layout["FORMULARLY_LOG_DIR"],
        layout["FORMULARLY_TEMP_DIR"],
        layout["FORMULARLY_TLS_DIR"],
        layout["FORMULARLY_RUNTIME_DIR"],
    ]
    if hasattr(os, "getuid"):
        folders.append(layout["XDG_RUNTIME_DIR"] / f"formularly-{os.getuid()}")
    sentinels: dict[Path, str] = {}
    for index, folder in enumerate(folders):
        folder.mkdir(parents=True, exist_ok=True)
        sentinel = folder / f"sentinel-{index}.txt"
        content = f"untouched {index}\n"
        sentinel.write_text(content, encoding="utf-8")
        sentinels[sentinel] = content
    instance = layout["LOCALAPPDATA"] / "Formularly" / "runtime" / "instance.json"
    instance_content = '{"sentinel": true, "version": "sentinel"}\n'
    instance.write_text(instance_content, encoding="utf-8")
    sentinels[instance] = instance_content
    for folder in (layout["FORMULARLY_RUNTIME_DIR"], layout["XDG_RUNTIME_DIR"]):
        try:
            os.chmod(folder, 0o700)
        except OSError:
            pass
    env = dict(os.environ)
    for key in [key for key in env if key.startswith("FORMULARLY_")]:
        env.pop(key, None)
    env.update({key: str(value) for key, value in layout.items()})
    env["FORMULARLY_NO_BROWSER"] = "1"
    return env, sentinels


class IsolatedProfileTests(unittest.TestCase):
    def test_profile_env_stays_inside_the_temporary_tree(self):
        with isolated_profile("formularly-isolation-unit-") as profile:
            self.assertTrue(profile.runtime.is_dir())
            self.assertTrue(profile.xdg_runtime.is_dir())
            env = profile.env()
            assert_isolated_env(env, profile.root)
            for key in ("HOME", "LOCALAPPDATA", "APPDATA", "XDG_RUNTIME_DIR"):
                self.assertTrue(Path(env[key]).is_relative_to(profile.root), key)

    def test_env_leak_is_reported(self):
        with isolated_profile("formularly-isolation-unit-") as profile:
            env = profile.env()
            env["LOCALAPPDATA"] = "/somewhere/real"
            with self.assertRaises(AssertionError) as caught:
                assert_isolated_env(env, profile.root)
            self.assertIn("LOCALAPPDATA", str(caught.exception))

    def test_profile_ignores_parent_formularly_overrides(self):
        with isolated_profile("formularly-isolation-unit-") as profile:
            base = {"FORMULARLY_TLS_CERT": "/real/cert", "FORMULARLY_HOME": "/real/home"}
            env = profile.env(base=base)
            self.assertNotIn("FORMULARLY_TLS_CERT", env)
            self.assertEqual(env["FORMULARLY_HOME"], str(profile.formularly_home))


class RealProfileGuardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="formularly-guard-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.real = self.root / "Formularly" / "runtime"
        self.real.mkdir(parents=True)
        self.file = self.real / "instance.json"
        self.file.write_text('{"port": 1}\n', encoding="utf-8")

    def test_untouched_profile_passes(self):
        with RealProfileGuard(env={}, extra_paths=[self.root / "Formularly"]) as guard:
            self.file.read_text(encoding="utf-8")
        self.assertEqual(guard.changed(), [])

    def test_rewritten_file_is_reported(self):
        with self.assertRaises(AssertionError) as caught:
            with RealProfileGuard(env={}, extra_paths=[self.root / "Formularly"]):
                self.file.write_text('{"port": 2}\n', encoding="utf-8")
        self.assertIn("instance.json", str(caught.exception))
        self.assertIn("changed", str(caught.exception))

    def test_new_and_removed_files_are_reported(self):
        with self.assertRaises(AssertionError) as caught:
            with RealProfileGuard(env={}, extra_paths=[self.root / "Formularly"]):
                (self.real / "new.json").write_text("{}", encoding="utf-8")
        self.assertIn("new.json", str(caught.exception))

        with self.assertRaises(AssertionError) as caught:
            with RealProfileGuard(env={}, extra_paths=[self.root / "Formularly"]):
                self.file.unlink()
        self.assertIn("instance.json", str(caught.exception))

    def test_new_profile_folder_is_reported(self):
        missing = self.root / "Formularly" / "ole"
        with self.assertRaises(AssertionError) as caught:
            with RealProfileGuard(env={}, extra_paths=[missing]):
                missing.mkdir()
                (missing / "request.json").write_text("{}", encoding="utf-8")
        self.assertIn("new folder", str(caught.exception))


class RunningServerIsolationTests(unittest.TestCase):
    def _exercise(self, mode: str, binary: Path | None) -> None:
        with tempfile.TemporaryDirectory(prefix="formularly-isolation-run-") as folder:
            base = Path(folder)
            env, sentinels = _sentinel_layout(base / "sentinel")
            with mock.patch.dict(os.environ, env, clear=True):
                with RealProfileGuard() as guard:
                    with server_support.running_server(
                        ROOT, mode=mode, binary=binary, label=f"isolation_{mode}"
                    ) as server:
                        health = json.loads(
                            urllib.request.urlopen(urllib.request.Request(server.base + "/api/health", headers={"X-Formularly-Client": "local"}), timeout=15).read()
                        )
                        self.assertEqual(health["name"], "Formularly")
                        session = json.loads(
                            urllib.request.urlopen(
                                server.base + "/api/handoff/session", timeout=15
                            ).read()
                        )
                        token = session["token"]
                        origin = {"Origin": server.base}
                        document = base / "doc.tex"
                        document.write_text("x^2+1", encoding="utf-8")
                        request = urllib.request.Request(
                            server.base + "/api/handoff/open",
                            data=json.dumps(
                                {
                                    "request_id": "1" * 32,
                                    "path": str(document),
                                    "mode": "panel",
                                    "issued_at": int(time.time()),
                                    "origin": "word",
                                }
                            ).encode("utf-8"),
                            headers={
                                "Content-Type": "application/json",
                                "Authorization": f"Bearer {token}",
                                **origin,
                            },
                            method="POST",
                        )
                        opened = json.loads(urllib.request.urlopen(request, timeout=15).read())
                        self.assertTrue(opened["ok"], opened)
                        export = urllib.request.Request(
                            server.base + "/api/export/docx",
                            data=json.dumps({"title": "Isolation", "latex": "x^2"}).encode("utf-8"),
                            headers={"Content-Type": "application/json", **origin},
                            method="POST",
                        )
                        exported = urllib.request.urlopen(export, timeout=30).read()
                        self.assertTrue(exported.startswith(b"PK"))
                        open_request = urllib.request.Request(
                            server.base + "/api/open/request",
                            data=json.dumps(
                                {"equationId": "eq_ABC123DEF456", "mode": "window", "host": "word"}
                            ).encode("utf-8"),
                            headers={"Content-Type": "application/json", **origin},
                            method="POST",
                        )
                        minted = json.loads(urlopen_json(open_request))
                        self.assertTrue(minted["ok"], minted)
                        self.assertTrue((server.state_dir / "instance.json").is_file())
                        if mode == "native":
                            ole = urllib.request.Request(
                                server.base + "/api/ole/sessions",
                                data=json.dumps(
                                    {"session_id": "2" * 32, "latex": "x^2", "title": "Isolation"}
                                ).encode("utf-8"),
                                headers={
                                    "Content-Type": "application/json",
                                    "Authorization": f"Bearer {token}",
                                    **origin,
                                },
                                method="POST",
                            )
                            created = json.loads(urlopen_json(ole))
                            self.assertTrue(created["ok"], created)
                            self.assertTrue((server.state_dir / "ole-edit" / ("2" * 32)).is_dir())
                    guard.assert_unchanged("isolated server run")
            for sentinel, content in sentinels.items():
                self.assertTrue(sentinel.is_file(), sentinel)
                self.assertEqual(sentinel.read_text(encoding="utf-8"), content, sentinel)

    def test_python_server_uses_its_own_profile(self):
        try:
            import lxml  # noqa: F401
        except Exception:
            self.skipTest("the Python development server needs lxml")
        self._exercise("python", None)

    def test_native_server_uses_its_own_profile(self):
        binary = _native_binary()
        if binary is None:
            self.skipTest("native formularly binary not found")
        self._exercise("native", binary)


def urlopen_json(request, timeout: float = 20):
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


class SmokeServerIsolationTests(unittest.TestCase):
    def test_smoke_server_leaves_the_real_profile_untouched(self):
        node = _node_executable()
        binary = _native_binary()
        if node is None:
            self.skipTest("node is not available")
        if binary is None:
            self.skipTest("native formularly binary not found")
        script = ROOT / "scripts" / "ci" / "smoke_server.mjs"
        with tempfile.TemporaryDirectory(prefix="formularly-smoke-guard-") as folder:
            env, sentinels = _sentinel_layout(Path(folder) / "sentinel")
            with mock.patch.dict(os.environ, env, clear=True):
                with RealProfileGuard(env=env) as guard:
                    proc = subprocess.run(
                        [node, str(script), "--bin", str(binary), "--root", str(ROOT), "--timeout", "30"],
                        cwd=str(ROOT),
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=120,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    self.assertIn("Smoke test passed", proc.stdout)
                    guard.assert_unchanged("smoke server run")
            for sentinel, content in sentinels.items():
                self.assertEqual(sentinel.read_text(encoding="utf-8"), content, sentinel)


if __name__ == "__main__":
    unittest.main(verbosity=2)
