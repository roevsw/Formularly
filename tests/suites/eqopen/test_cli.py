"""Command-line entry point: link, parse, open, open-file, register, settings."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from _support import ROOT, isolated_env, make_workdir

from equation_editor.eqopen.broker import OpenBroker
from equation_editor.eqopen.cli import main
from equation_editor.eqopen.instance import InstanceServer, PendingStore
from equation_editor.eqopen.settings import SettingsStore
from equation_editor.eqopen.tokens import TokenCodec, generate_key

EQ = "eq_ABC123DEF456"


class CliMixin:
    def run_cli(self, argv, *, opener=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv, opener=opener)
        return code, out.getvalue(), err.getvalue()


class TestCli(CliMixin, unittest.TestCase):
    def setUp(self):
        self.workdir = make_workdir(self)
        self.env = isolated_env(self.workdir)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)

    def start_instance(self, broker=None):
        broker = broker or OpenBroker(codec=TokenCodec.from_config(), settings_store=SettingsStore())
        seen = []

        def handler(request):
            seen.append(request)
            if request.get("action") == "shutdown":
                return {"ok": True, "stopping": True}
            return broker.handle_instance_request(request, focus=lambda result: seen.append({"focused": result}))

        server = InstanceServer(handler).start()
        self.addCleanup(server.stop)
        return server, broker, seen

    def test_link_parse_and_round_trip(self):
        code, out, err = self.run_cli(["link", "--id", EQ, "--doc", "C:/Docs/a b.docx", "--rev", "2",
                                       "--mode", "window", "--host", "word", "--json"])
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["equationId"], EQ)
        self.assertEqual(data["mode"], "window")
        self.assertTrue(data["url"].startswith("formularly://open?token="))
        self.assertTrue(data["webUrl"].startswith("http://127.0.0.1:8000/#open="))

        code, out, _ = self.run_cli(["parse", data["url"], "--verify", "--json"])
        self.assertEqual(code, 0)
        parsed = json.loads(out)
        self.assertTrue(parsed["verified"])
        self.assertEqual(parsed["equationId"], EQ)
        self.assertEqual(parsed["rev"], 2)

        code, out, _ = self.run_cli(["link", "--id", EQ, "--url", "web"])
        self.assertEqual(code, 0)
        self.assertTrue(out.strip().startswith("http://127.0.0.1:8000/#open="))
        code, out, _ = self.run_cli(["link", "--id", EQ, "--url", "both"])
        self.assertEqual(len(out.strip().splitlines()), 2)

    def test_link_errors(self):
        code, out, _ = self.run_cli(["link", "--id", "bad id", "--json"])
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(out)["ok"])
        code, out, _ = self.run_cli(["link", "--id", EQ, "--mode", "fullscreen", "--json"])
        self.assertEqual(code, 2)
        code, out, _ = self.run_cli(["link", "--id", EQ, "--ttl", "0", "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["code"], "invalid_ttl")

    def test_parse_rejections_and_expired_token(self):
        code, out, _ = self.run_cli(["parse", "javascript:alert(1)", "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["code"], "unsupported_scheme")
        codec = TokenCodec.from_config()
        expired, _ = codec.mint_open(equation_id=EQ, ttl=60, now=time.time() - 1000)
        code, out, _ = self.run_cli(["parse", expired, "--verify", "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["code"], "expired")
        from equation_editor.eqopen.tokens import b64url_decode, b64url_encode
        version, payload, signature = expired.split(".")
        sig_bytes = bytearray(b64url_decode(signature))
        sig_bytes[0] ^= 0x01
        tampered = f"{version}.{payload}.{b64url_encode(bytes(sig_bytes))}"
        code, out, _ = self.run_cli(["parse", tampered, "--verify", "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["code"], "bad_signature")

    def test_open_without_instance_records_pending_and_opens_browser(self):
        code, out, _ = self.run_cli(["link", "--id", EQ, "--mode", "panel", "--json"])
        link = json.loads(out)
        opened = []
        code, out, err = self.run_cli(["open", link["url"], "--json"], opener=opened.append)
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["via"], "web")
        self.assertTrue(data["launched"])
        self.assertEqual(len(opened), 1)
        self.assertIn("#open=" + data["token"], opened[0])
        pending = PendingStore().list()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["token"], data["token"])
        self.assertEqual(pending[0]["mode"], "panel")

        # --no-browser leaves the browser alone.
        code, out, _ = self.run_cli(["link", "--id", EQ, "--json"])
        token = json.loads(out)["token"]
        opened.clear()
        code, out, _ = self.run_cli(["open", token, "--no-browser", "--json"], opener=opened.append)
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out)["launched"])
        self.assertEqual(opened, [])

    def test_open_mode_override_remints_token(self):
        codec = TokenCodec.from_config()
        token, _ = codec.mint_open(equation_id=EQ, mode="panel")
        opened = []
        code, out, _ = self.run_cli(["open", token, "--mode", "window", "--no-browser", "--json"], opener=opened.append)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["mode"], "window")
        parsed = codec.verify(data["token"])
        self.assertEqual(parsed.mode, "window")
        self.assertEqual(parsed.equation_id, EQ)
        self.assertNotEqual(data["token"], token)
        # The original token was not consumed by re-minting.
        self.assertFalse(json.loads(self.run_cli(["parse", token, "--verify", "--json"])[1]).get("consumed", False))

    def test_open_forwards_to_running_instance(self):
        server, broker, seen = self.start_instance()
        link = json.loads(self.run_cli(["link", "--id", EQ, "--rev", "3", "--mode", "window", "--json"])[1])
        code, out, err = self.run_cli(["open", link["url"], "--json"])
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["via"], "instance")
        self.assertTrue(data["focused"])
        self.assertEqual(broker.active()["active"]["equationId"], EQ)
        self.assertEqual(broker.active()["active"]["mode"], "window")
        self.assertEqual(PendingStore().list(), [])
        # Reusing the same one-time link is rejected.
        code, out, _ = self.run_cli(["open", link["url"], "--json"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out)["code"], "already_consumed")

    def test_reuse_instance_false_skips_running_instance(self):
        self.start_instance()
        self.run_cli(["settings", "set", "reuse-instance", "false", "--json"])
        link = json.loads(self.run_cli(["link", "--id", EQ, "--json"])[1])
        opened = []
        code, out, _ = self.run_cli(["open", link["url"], "--json"], opener=opened.append)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["via"], "web")
        self.assertEqual(len(opened), 1)

    def test_open_id_link_mints_and_queues(self):
        opened = []
        code, out, _ = self.run_cli(["open", "formularly://equation/eq_ABC123DEF456?doc=a.docx&rev=2", "--json"],
                                    opener=opened.append)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["equationId"], EQ)
        self.assertEqual(data["rev"], 2)
        self.assertEqual(data["via"], "web")
        pending = PendingStore().list()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["document"], "a.docx")

    def test_open_rejects_bad_and_expired_links(self):
        code, out, _ = self.run_cli(["open", "https://evil.example/#open=fq1.aaa.bbb", "--no-browser", "--json"])
        self.assertEqual(code, 2)
        codec = TokenCodec.from_config()
        expired, _ = codec.mint_open(equation_id=EQ, ttl=10, now=time.time() - 500)
        code, out, _ = self.run_cli(["open", expired, "--no-browser", "--json"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out)["code"], "expired")
        code, out, _ = self.run_cli(["open", "javascript:alert(1)", "--json"])
        self.assertEqual(code, 2)

    def test_dry_run_changes_nothing(self):
        opened = []
        link = json.loads(self.run_cli(["link", "--id", EQ, "--json"])[1])
        code, out, _ = self.run_cli(["open", link["url"], "--dry-run", "--json"], opener=opened.append)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["dryRun"])
        self.assertEqual(opened, [])
        self.assertEqual(PendingStore().list(), [])
        # Still unused.
        self.assertNotIn("expired", self.run_cli(["parse", link["token"], "--verify", "--json"])[1])

    def test_open_file(self):
        eqe = self.workdir / "equation.eqe"
        eqe.write_text(json.dumps({"format": "equation-editor", "ast": {"version": 1, "type": "math", "children": []}}), encoding="utf-8")
        code, out, _ = self.run_cli(["open-file", str(eqe), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["via"], "pending")
        pending = PendingStore().list()
        self.assertEqual(pending[0]["kind"], "file")
        self.assertEqual(Path(pending[0]["path"]), eqe.resolve())

        server, broker, seen = self.start_instance()
        code, out, _ = self.run_cli(["open-file", str(eqe), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["via"], "instance")
        self.assertEqual(Path(seen[0]["path"]), eqe.resolve())
        self.assertEqual(seen[0]["action"], "open_file")

        bad = self.workdir / "notes.txt"
        bad.write_text("x", encoding="utf-8")
        self.assertEqual(self.run_cli(["open-file", str(bad), "--json"])[0], 2)
        self.assertEqual(self.run_cli(["open-file", str(self.workdir / "missing.eqe"), "--json"])[0], 2)
        code, out, _ = self.run_cli(["open-file", str(eqe), "--dry-run", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["dryRun"])

    def test_settings_commands(self):
        code, out, _ = self.run_cli(["settings", "get", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["settings"]["openMode"], "panel")
        code, out, _ = self.run_cli(["settings", "set", "open-mode", "window", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["settings"]["openMode"], "window")
        code, out, _ = self.run_cli(["settings", "set", "port", "9123", "--json"])
        self.assertEqual(json.loads(out)["settings"]["port"], 9123)
        code, out, _ = self.run_cli(["settings", "set", "reuse-instance", "false", "--json"])
        self.assertFalse(json.loads(out)["settings"]["reuseInstance"])
        code, out, _ = self.run_cli(["settings", "set", "open-mode", "fullscreen", "--json"])
        self.assertEqual(code, 2)
        code, out, _ = self.run_cli(["settings", "set", "unknown", "x", "--json"])
        self.assertEqual(code, 2)
        code, out, _ = self.run_cli(["settings", "set", "port", "notanint", "--json"])
        self.assertEqual(code, 2)

    def test_pending_commands(self):
        store = PendingStore()
        store.append({"token": "fq1.a.b", "equationId": EQ, "expiresAt": time.time() + 300})
        code, out, _ = self.run_cli(["pending", "list", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["pending"]), 1)
        code, out, _ = self.run_cli(["pending", "take", "--json"])
        self.assertEqual(len(json.loads(out)["taken"]), 1)
        store.append({"token": "fq1.c.d", "equationId": EQ, "expiresAt": time.time() + 300})
        code, out, _ = self.run_cli(["pending", "clear", "--json"])
        self.assertEqual(json.loads(out)["cleared"], 1)

    def test_instance_status_and_stop(self):
        code, out, _ = self.run_cli(["instance", "status", "--json"])
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out)["running"])
        server, broker, seen = self.start_instance()
        code, out, _ = self.run_cli(["instance", "status", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertTrue(data["running"])
        self.assertEqual(data["pid"], os.getpid())
        code, out, _ = self.run_cli(["instance", "stop", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["running"])
        self.assertEqual(seen[-1]["action"], "shutdown")

    def test_register_all_platforms(self):
        out_dir = self.workdir / "artifacts"
        code, out, err = self.run_cli(["register", "--platform", "all", "--out", str(out_dir), "--json"])
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(set(data["files"]), {"windows", "macos", "linux"})
        self.assertTrue((out_dir / "windows" / "formularly.reg").exists())
        self.assertTrue((out_dir / "macos" / "Info.plist").exists())
        self.assertTrue((out_dir / "linux" / "formularly-url-handler.desktop").exists())
        self.assertTrue(all(Path(p).exists() for files in data["files"].values() for p in files))

    def test_help_and_unknown_command(self):
        code, out, _ = self.run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("formularly-open", out)
        code, _, _ = self.run_cli(["definitely-not-a-command"])
        self.assertEqual(code, 2)

    def test_subprocess_module_entry_point(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run([sys.executable, "-m", "equation_editor.eqopen", "link", "--id", EQ, "--json"],
                              cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["equationId"], EQ)
        proc2 = subprocess.run([sys.executable, "-m", "equation_editor.eqopen", "parse", data["url"], "--verify", "--json"],
                               cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertTrue(json.loads(proc2.stdout)["verified"])
        proc3 = subprocess.run([sys.executable, "-m", "equation_editor.eqopen", "parse", "not a link", "--json"],
                               cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc3.returncode, 2)
        self.assertFalse(json.loads(proc3.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
