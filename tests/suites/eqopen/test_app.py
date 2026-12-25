"""One-call application wiring."""
from __future__ import annotations

import unittest

from _support import isolated_env, make_workdir

from equation_editor.eqopen.app import start_app_services
from equation_editor.eqopen.instance import send_to_instance
from equation_editor.eqopen.server_api import api_for

EQ = "eq_ABC123DEF456"


class DummyHandler:
    def do_GET(self):  # pragma: no cover - replaced by install()
        raise AssertionError("not expected")

    def do_POST(self):  # pragma: no cover - replaced by install()
        raise AssertionError("not expected")


class TestAppServices(unittest.TestCase):
    def setUp(self):
        self.workdir = make_workdir(self)
        self.env = isolated_env(self.workdir)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)

    def test_start_attach_and_single_instance_election(self):
        focused = []
        opened = []
        stopped = []
        services = start_app_services(
            DummyHandler, focus=lambda res: focused.append(res),
            on_open=lambda res: opened.append(res["equationId"]),
            on_shutdown=lambda: stopped.append(True))
        self.addCleanup(services.stop)
        self.assertIsNotNone(services.instance)
        self.assertFalse(services.already_running)
        self.assertIs(api_for(DummyHandler), services.api)

        minted = services.api.handle("POST", "/api/open/request", {"equationId": EQ, "payload": {"ast": {"type": "math"}}})[1]
        response = send_to_instance({"action": "open", "token": minted["token"]})
        self.assertTrue(response["ok"])
        self.assertEqual(focused[0]["equationId"], EQ)
        self.assertEqual(focused[0]["payload"], {"ast": {"type": "math"}})
        consumed = services.api.handle("POST", "/api/open/consume", {"token": minted["token"]})
        self.assertEqual(consumed[0], 410)
        self.assertEqual(opened, [])

        second = start_app_services(DummyHandler)
        self.assertIsNone(second.instance)
        self.assertTrue(second.already_running)

        self.assertEqual(send_to_instance({"action": "shutdown"})["stopping"], True)
        self.assertEqual(stopped, [True])
        services.stop()
        third = start_app_services(None, start_ipc=True)
        self.addCleanup(third.stop)
        self.assertIsNotNone(third.instance)
        self.assertFalse(third.already_running)

    def test_start_without_ipc_or_handler(self):
        services = start_app_services(None, start_ipc=False)
        self.assertIsNone(services.instance)
        self.assertFalse(services.already_running)
        status, payload = services.api.handle("GET", "/api/open/health", None)
        self.assertEqual(status, 200)
        self.assertEqual(payload["service"], "eqopen")


if __name__ == "__main__":
    unittest.main()
