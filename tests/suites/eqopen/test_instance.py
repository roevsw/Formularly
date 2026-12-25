"""Single-instance IPC, stale cleanup and the pending-open queue."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
import unittest

from _support import ROOT, isolated_env, make_workdir

from equation_editor.eqopen.instance import (
    AlreadyRunning,
    InstanceError,
    InstanceServer,
    InstanceTimeout,
    PendingStore,
    cleanup_stale,
    encode_request,
    identity,
    instance_path,
    lock_path,
    read_instance,
    send_to_instance,
)


class TestInstanceServer(unittest.TestCase):
    def setUp(self):
        self.workdir = make_workdir(self)
        self.env = isolated_env(self.workdir)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)

    def make_server(self, handler=None, **kwargs):
        calls = []

        def default_handler(request):
            calls.append(request)
            if request.get("action") == "echo":
                return {"ok": True, "echo": request.get("value")}
            if request.get("action") == "fail":
                exc = RuntimeError("handler exploded")
                exc.code = "custom_failure"  # type: ignore[attr-defined]
                raise exc
            return {"ok": True, "action": request.get("action")}

        server = InstanceServer(handler or default_handler, **kwargs).start()
        self.addCleanup(server.stop)
        return server, calls

    def test_ping_echo_and_instance_record(self):
        server, calls = self.make_server()
        self.assertTrue(server.running)
        self.assertTrue(server.instance_file.exists())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(server.instance_file.stat().st_mode), 0o600)
        record = read_instance()
        self.assertIsNotNone(record)
        self.assertEqual(record.pid, os.getpid())
        self.assertEqual(record.address, server.address)
        self.assertEqual(len(record.secret), 32)
        if sys.platform.startswith("linux"):
            self.assertTrue(server.address.startswith("@"))
        response = send_to_instance({"action": "echo", "value": 42})
        self.assertEqual(response["ok"], True)
        self.assertEqual(response["echo"], 42)
        self.assertEqual(response["pid"], os.getpid())
        self.assertEqual(len(calls), 1)
        self.assertEqual(server.requests_handled, 1)

    def test_handler_errors_become_error_responses(self):
        server, _ = self.make_server()
        response = send_to_instance({"action": "fail"})
        self.assertFalse(response["ok"])
        self.assertEqual(response["code"], "custom_failure")
        self.assertIn("handler exploded", response["error"])
        self.assertTrue(server.running)

    def test_invalid_requests_rejected(self):
        server, _ = self.make_server()
        from multiprocessing.connection import Client
        from equation_editor.eqopen.instance import connect_address

        record = read_instance()
        for payload in ([], {}, {"action": ""}, {"action": 7}):
            conn = Client(connect_address(record.address), family=record.family, authkey=record.secret)
            conn.send(payload)
            self.assertTrue(conn.poll(3.0))
            response = conn.recv()
            conn.close()
            self.assertFalse(response["ok"])
            self.assertIn(response["code"], ("bad_request", "handler_error"))

    def test_second_server_is_rejected_and_restart_works(self):
        server, _ = self.make_server()
        second = InstanceServer(lambda req: {"ok": True})
        with self.assertRaises(AlreadyRunning):
            second.start()
        server.stop()
        self.assertFalse(server.running)
        self.assertIsNone(read_instance())
        self.assertIsNone(send_to_instance({"action": "echo", "value": 1}))
        replacement = InstanceServer(lambda req: {"ok": True, "replacement": True}).start()
        self.addCleanup(replacement.stop)
        self.assertTrue(send_to_instance({"action": "anything"})["replacement"])

    def test_slow_handler_times_out_without_breaking_server(self):
        def slow(request):
            if request.get("action") == "slow":
                time.sleep(0.6)
                return {"ok": True, "slow": True}
            return {"ok": True, "fast": True}

        server, _ = self.make_server(handler=slow)
        with self.assertRaises(InstanceTimeout):
            send_to_instance({"action": "slow"}, timeout=0.05)
        self.assertEqual(send_to_instance({"action": "fast"}, timeout=3.0)["fast"], True)

    def test_stale_record_is_cleaned_up(self):
        dead = InstanceServer(lambda req: {"ok": True})
        dead.address = "@formularly-dead-000000000000" if sys.platform.startswith("linux") else str(self.workdir / "dead.sock")
        if not sys.platform.startswith("linux"):
            dead.address = str(self.workdir / "dead.sock")
        from equation_editor.eqopen.settings import atomic_write_text
        from equation_editor.eqopen.instance import InstanceRecord
        record = InstanceRecord(pid=999999, address=dead.address, family="AF_UNIX" if os.name != "nt" else "AF_PIPE",
                                secret=b"k" * 32, started=1.0)
        atomic_write_text(instance_path(), json.dumps(record.to_dict()))
        if not sys.platform.startswith("linux") and os.name != "nt":
            (self.workdir / "dead.sock").write_text("", encoding="utf-8")
        self.assertIsNone(send_to_instance({"action": "ping"}, timeout=0.5))
        self.assertFalse(instance_path().exists())

    def test_cleanup_stale_respects_running_lock(self):
        server, _ = self.make_server()
        self.assertFalse(cleanup_stale())
        self.assertTrue(server.instance_file.exists())

    def test_oversized_request_rejected_before_connect(self):
        self.make_server()
        with self.assertRaises(InstanceError):
            send_to_instance({"action": "echo", "value": "x" * (1024 * 1024 + 10)})
        self.assertTrue(instance_path().exists())

    def test_malformed_instance_record_raises(self):
        from equation_editor.eqopen.settings import atomic_write_text
        atomic_write_text(instance_path(), "{not json")
        with self.assertRaises(InstanceError):
            read_instance()

    def test_cross_process_request(self):
        script = self.workdir / "child_server.py"
        script.write_text(
            "import os, sys, threading\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from equation_editor.eqopen.instance import InstanceServer\n"
            "stop = threading.Event()\n"
            "def handler(req):\n"
            "    if req.get('action') == 'shutdown':\n"
            "        stop.set()\n"
            "        return {'ok': True, 'stopping': True}\n"
            "    return {'ok': True, 'echo': req.get('value'), 'pid': os.getpid()}\n"
            "srv = InstanceServer(handler).start()\n"
            "print('READY', os.getpid(), flush=True)\n"
            "stop.wait(15)\n"
            "srv.stop()\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.Popen([sys.executable, str(script)], cwd=str(self.workdir), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not instance_path().exists():
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        if not instance_path().exists():
            out, err = proc.communicate(timeout=5)
            self.fail(f"child server did not start: stdout={out!r} stderr={err!r}")
        ready = proc.stdout.readline()
        if not ready.startswith("READY"):
            out, err = proc.communicate(timeout=5)
            self.fail(f"child server did not report READY: stdout={ready + out!r} stderr={err!r}")
        child_pid = int(ready.split()[1])
        response = send_to_instance({"action": "echo", "value": "hello"})
        self.assertTrue(response["ok"])
        self.assertEqual(response["echo"], "hello")
        self.assertEqual(response["pid"], child_pid)
        if os.name != "nt":
            self.assertEqual(response["pid"], proc.pid)
        shutdown = send_to_instance({"action": "shutdown"})
        self.assertTrue(shutdown["stopping"])
        proc.wait(timeout=10)
        out, err = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, err)
        self.assertIn("READY", ready)
        self.assertFalse(instance_path().exists())


class TestPendingStore(unittest.TestCase):
    def setUp(self):
        self.workdir = make_workdir(self)
        self.env = isolated_env(self.workdir)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)

    def test_append_list_take_clear_and_pop(self):
        store = PendingStore()
        self.assertEqual(store.list(), [])
        first = store.append({"token": "fq1.a.b", "equationId": "eq_ABC123DEF456", "expiresAt": time.time() + 300})
        store.append({"token": "fq1.c.d", "equationId": "eq_ABC123DEF456", "expiresAt": time.time() + 300})
        self.assertEqual(len(store.list()), 2)
        self.assertEqual(first["equationId"], "eq_ABC123DEF456")
        self.assertIn("createdAt", first)
        self.assertTrue(store.remove_token("fq1.a.b"))
        self.assertFalse(store.remove_token("fq1.a.b"))
        left = store.list()
        self.assertEqual([entry["token"] for entry in left], ["fq1.c.d"])
        taken = PendingStore().take()
        self.assertEqual(len(taken), 1)
        self.assertEqual(store.list(), [])
        store.append({"token": "fq1.e.f"})
        self.assertEqual(store.clear(), 1)
        self.assertEqual(store.list(), [])

    def test_expired_entries_are_pruned(self):
        store = PendingStore()
        store.append({"token": "fq1.old.one", "expiresAt": time.time() - 3600})
        store.append({"token": "fq1.fresh.one", "expiresAt": time.time() + 300})
        entries = store.list()
        self.assertEqual([entry["token"] for entry in entries], ["fq1.fresh.one"])

    def test_pop_token_returns_matching_entry(self):
        store = PendingStore()
        store.append({"token": "fq1.a.b", "equationId": "eq_ABC123DEF456"})
        store.append({"token": "fq1.c.d", "equationId": "eq_XYZ123456789"})
        found = store.pop_token("fq1.c.d")
        self.assertEqual(found["equationId"], "eq_XYZ123456789")
        self.assertIsNone(store.pop_token("fq1.c.d"))
        self.assertEqual(len(store.list()), 1)

    def test_corrupt_pending_file_reported(self):
        store = PendingStore()
        store.path.parent.mkdir(parents=True, exist_ok=True)
        store.path.write_text("{bad", encoding="utf-8")
        with self.assertRaises(InstanceError):
            store.list()
        store.path.write_text("{}", encoding="utf-8")
        with self.assertRaises(InstanceError):
            store.list()

    def test_identity_is_stable_and_environment_scoped(self):
        first = identity()
        self.assertEqual(first, identity())
        self.assertRegex(first, r"^[0-9a-f]{12}$")


if __name__ == "__main__":
    unittest.main()
