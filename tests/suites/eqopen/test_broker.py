"""Open broker: minting, single-use consumption, replay guard and active state."""
from __future__ import annotations

import os
import stat
import threading
import time
import unittest

from _support import isolated_env, make_workdir

from equation_editor.eqopen.broker import BrokerError, OpenBroker, ReplayGuard
from equation_editor.eqopen.instance import PendingStore
from equation_editor.eqopen.settings import SettingsStore
from equation_editor.eqopen.tokens import TokenCodec, generate_key

EQ = "eq_ABC123DEF456"


class MutableClock:
    def __init__(self, start: float = 1_700_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestOpenBroker(unittest.TestCase):
    def setUp(self):
        self.workdir = make_workdir(self)
        self.env = isolated_env(self.workdir)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        self.clock = MutableClock()
        self.codec = TokenCodec(generate_key())
        self.store = SettingsStore()
        self.broker = OpenBroker(codec=self.codec, settings_store=self.store, clock=self.clock)

    def test_request_open_uses_settings_mode_and_builds_urls(self):
        self.store.set_open_mode("window")
        result = self.broker.request_open(equation_id=EQ, document="C:/Docs/paper.docx", rev=3, host="word", source="test")
        self.assertTrue(result["ok"])
        self.assertEqual(result["equationId"], EQ)
        self.assertEqual(result["mode"], "window")
        self.assertEqual(result["document"], "C:/Docs/paper.docx")
        self.assertEqual(result["rev"], 3)
        self.assertEqual(result["host"], "word")
        self.assertIn("formularly://open?token=" + result["token"], result["url"])
        self.assertIn("http://127.0.0.1:8000/#open=" + result["token"], result["webUrl"])
        self.assertEqual(result["expiresIn"], 900)
        parsed = self.codec.verify(result["token"], now=self.clock.now)
        self.assertEqual(parsed.equation_id, EQ)
        self.assertEqual(parsed.mode, "window")
        self.assertEqual(parsed.nonce, result["requestId"])

    def test_explicit_mode_and_web_base_override(self):
        result = self.broker.request_open(equation_id=EQ, mode="panel", web_base="https://localhost:9443")
        self.assertEqual(result["mode"], "panel")
        self.assertTrue(result["webUrl"].startswith("https://localhost:9443/#open="))
        # mode "auto" follows the persisted setting.
        self.store.set_open_mode("window")
        self.assertEqual(self.broker.request_open(equation_id=EQ, mode="auto")["mode"], "window")

    def test_consume_returns_payload_once(self):
        payload = {"ast": {"version": 1, "type": "math", "children": []}, "latex": "x^2", "title": "Square"}
        minted = self.broker.request_open(equation_id=EQ, document="a.docx", rev=2, payload=payload)
        first = self.broker.consume(minted["token"])
        self.assertEqual(first["equationId"], EQ)
        self.assertEqual(first["document"], "a.docx")
        self.assertEqual(first["rev"], 2)
        self.assertEqual(first["payload"], payload)
        self.assertTrue(first["wasPending"])
        with self.assertRaises(BrokerError) as ctx:
            self.broker.consume(minted["token"])
        self.assertEqual(ctx.exception.code, "already_consumed")
        self.assertEqual(ctx.exception.status, 410)

    def test_replay_guard_survives_broker_restart(self):
        minted = self.broker.request_open(equation_id=EQ, payload={"ast": {"type": "math"}})
        self.broker.consume(minted["token"])
        restarted = OpenBroker(codec=self.codec, settings_store=self.store, clock=self.clock)
        with self.assertRaises(BrokerError) as ctx:
            restarted.consume(minted["token"])
        self.assertEqual(ctx.exception.code, "already_consumed")

    def test_persisted_pending_payload_survives_restart(self):
        minted = self.broker.request_open(equation_id=EQ, document="cold.docx", payload={"ast": {"type": "math"}}, persist=True)
        pending = PendingStore(clock=self.clock).list()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["token"], minted["token"])
        self.assertEqual(pending[0]["payload"], {"ast": {"type": "math"}})
        restarted = OpenBroker(codec=self.codec, settings_store=self.store, clock=self.clock)
        result = restarted.consume(minted["token"])
        self.assertEqual(result["payload"], {"ast": {"type": "math"}})
        self.assertEqual(result["document"], "cold.docx")
        self.assertEqual(PendingStore(clock=self.clock).list(), [])

    def test_resolve_is_non_consuming_and_reports_state(self):
        minted = self.broker.request_open(equation_id=EQ, rev=4)
        before = self.broker.resolve(minted["token"])
        self.assertTrue(before["valid"])
        self.assertFalse(before["consumed"])
        self.assertTrue(before["pending"])
        self.assertEqual(before["equationId"], EQ)
        self.assertEqual(before["rev"], 4)
        self.broker.consume(minted["token"])
        after = self.broker.resolve(minted["token"])
        self.assertTrue(after["consumed"])
        self.assertFalse(after["pending"])

    def test_expiry_is_enforced(self):
        minted = self.broker.request_open(equation_id=EQ, ttl=60)
        self.clock.advance(61)
        with self.assertRaises(BrokerError) as ctx:
            self.broker.consume(minted["token"])
        self.assertEqual(ctx.exception.code, "expired")
        self.assertEqual(ctx.exception.status, 410)
        with self.assertRaises(BrokerError):
            self.broker.resolve(minted["token"])

    def test_expect_equation_mismatch(self):
        minted = self.broker.request_open(equation_id=EQ)
        with self.assertRaises(BrokerError) as ctx:
            self.broker.consume(minted["token"], expect_equation_id="eq_OTHER0000000")
        self.assertEqual(ctx.exception.code, "equation_mismatch")
        self.assertEqual(ctx.exception.status, 409)

    def test_cancel_prevents_later_use(self):
        minted = self.broker.request_open(equation_id=EQ)
        cancelled = self.broker.cancel(minted["token"])
        self.assertTrue(cancelled["cancelled"])
        with self.assertRaises(BrokerError) as ctx:
            self.broker.consume(minted["token"])
        self.assertEqual(ctx.exception.code, "already_consumed")
        again = self.broker.cancel(minted["token"])
        self.assertTrue(again["alreadyConsumed"])

    def test_concurrent_consume_only_succeeds_once(self):
        minted = self.broker.request_open(equation_id=EQ)
        results = []
        errors = []

        def worker():
            try:
                results.append(self.broker.consume(minted["token"]))
            except BrokerError as exc:
                errors.append(exc.code)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(errors, ["already_consumed"] * 3)

    def test_request_validation(self):
        cases = [
            ({"equation_id": None}, "invalid_field", 400),
            ({"equation_id": "bad id"}, "invalid_field", 400),
            ({"equation_id": EQ, "mode": "fullscreen"}, "invalid_mode", 400),
            ({"equation_id": EQ, "host": "Bad Host"}, "invalid_field", 400),
            ({"equation_id": EQ, "action": "delete"}, "invalid_action", 400),
            ({"equation_id": EQ, "ttl": 0}, "invalid_ttl", 400),
            ({"equation_id": EQ, "ttl": 999999}, "invalid_ttl", 400),
            ({"equation_id": EQ, "payload": "text"}, "invalid_payload", 400),
            ({"equation_id": EQ, "payload": {"x": float("nan")}}, "invalid_payload", 400),
            ({"equation_id": EQ, "payload": {"x": "y" * 1_100_000}}, "payload_too_large", 413),
            ({"equation_id": EQ, "rev": -1}, "invalid_field", 400),
            ({"equation_id": EQ, "document": "bad\x00doc"}, "invalid_field", 400),
        ]
        for kwargs, code, status in cases:
            with self.assertRaises(BrokerError, msg=repr(kwargs)[:80]) as ctx:
                self.broker.request_open(**kwargs)
            self.assertEqual(ctx.exception.code, code)
            self.assertEqual(ctx.exception.status, status)

    def test_active_state_and_mode(self):
        self.assertIsNone(self.broker.active()["active"])
        active = self.broker.set_active(equation_id=EQ, document="a.docx", rev=5, mode="panel", window_id="panel-1")
        self.assertEqual(active["active"]["equationId"], EQ)
        self.assertEqual(active["active"]["windowId"], "panel-1")
        state = self.broker.active()
        self.assertEqual(state["active"]["equationId"], EQ)
        self.assertEqual(state["openMode"], "panel")
        self.assertEqual(self.broker.set_mode("window")["openMode"], "window")
        self.assertEqual(self.broker.get_mode()["openMode"], "window")
        with self.assertRaises(BrokerError):
            self.broker.set_mode("fullscreen")
        self.assertIsNone(self.broker.clear_active()["active"])
        with self.assertRaises(BrokerError):
            self.broker.set_active(equation_id="bad id")

    def test_instance_request_handler(self):
        focused = []
        minted = self.broker.request_open(equation_id=EQ, rev=2)
        self.assertEqual(self.broker.handle_instance_request({"action": "ping"})["service"], "formularly-open")
        result = self.broker.handle_instance_request(
            {"action": "open", "token": minted["token"]}, focus=lambda res: focused.append(res["equationId"]))
        self.assertEqual(result["equationId"], EQ)
        self.assertTrue(result["focused"])
        self.assertEqual(focused, [EQ])
        self.assertEqual(self.broker.active()["active"]["equationId"], EQ)

        minted_payload = self.broker.handle_instance_request(
            {"action": "open", "request": {"equationId": EQ, "document": "b.docx", "rev": 1, "mode": "window",
                                           "payload": {"ast": {"type": "math"}}}})
        self.assertEqual(minted_payload["mode"], "window")
        self.assertEqual(minted_payload["payload"], {"ast": {"type": "math"}})
        self.assertEqual(self.broker.handle_instance_request({"action": "set_mode", "mode": "panel"})["openMode"], "panel")
        self.assertEqual(self.broker.handle_instance_request({"action": "open_file", "path": "/tmp/a.eqe"})["path"], "/tmp/a.eqe")
        self.assertTrue(self.broker.handle_instance_request({"action": "focus"})["focused"])
        with self.assertRaises(BrokerError):
            self.broker.handle_instance_request({"action": "open"})
        with self.assertRaises(BrokerError):
            self.broker.handle_instance_request({"action": "bogus"})


class TestReplayGuard(unittest.TestCase):
    def test_guard_prunes_old_nonces(self):
        workdir = make_workdir(self)
        with isolated_env(workdir):
            clock = MutableClock(1_000.0)
            guard = ReplayGuard(clock=clock)
            self.assertTrue(guard.check_and_mark("nonce12345678", 1_060))
            self.assertFalse(guard.check_and_mark("nonce12345678", 1_060))
            self.assertTrue(guard.is_consumed("nonce12345678"))
            clock.advance(10_000)
            self.assertFalse(guard.is_consumed("nonce12345678"))
            self.assertTrue(guard.check_and_mark("nonce12345678", None))
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(guard.path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
