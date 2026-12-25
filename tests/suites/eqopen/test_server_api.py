"""Local HTTP open API: standalone server, CORS checks and server.py wiring."""
from __future__ import annotations

import http.client
import json
import sys
import threading
import unittest

from _support import isolated_env, make_workdir, repo_root

from equation_editor.eqopen.broker import OpenBroker
from equation_editor.eqopen.instance import InstanceServer, PendingStore
from equation_editor.eqopen.server_api import OpenApi, api_for, install, make_open_server
from equation_editor.eqopen.settings import SettingsStore
from equation_editor.eqopen.tokens import TokenCodec, generate_key

EQ = "eq_ABC123DEF456"


class HttpClient:
    def __init__(self, port: int):
        self.port = port

    def request(self, method: str, path: str, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        payload = None
        hdrs = {"X-Formularly-Client": "local", **(headers or {})}
        if body is not None:
            payload = body if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=payload, headers=hdrs)
            response = conn.getresponse()
            raw = response.read()
            parsed = None
            if raw:
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except ValueError:
                    parsed = raw
            headers = {key.lower(): value for key, value in response.getheaders()}
            return response.status, headers, parsed
        finally:
            conn.close()


class TestOpenApiHttp(unittest.TestCase):
    def setUp(self):
        self.workdir = make_workdir(self)
        self.env = isolated_env(self.workdir)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        self.codec = TokenCodec(generate_key())
        self.store = SettingsStore()
        self.broker = OpenBroker(codec=self.codec, settings_store=self.store)
        self.events = []
        self.api = OpenApi(broker=self.broker, settings_store=self.store, on_open=lambda res: self.events.append(res["equationId"]))
        self.server = make_open_server(self.api, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.http = HttpClient(self.port)

    def test_health_request_consume_resolve_flow(self):
        status, _, data = self.http.request("GET", "/api/open/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["service"], "eqopen")
        self.assertEqual(data["pending"], 0)

        status, _, minted = self.http.request("POST", "/api/open/request", {
            "equationId": EQ, "document": "paper.docx", "rev": 3, "mode": "window",
            "host": "word", "payload": {"ast": {"type": "math", "children": []}, "latex": "x^2"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(minted["equationId"], EQ)
        self.assertEqual(minted["mode"], "window")
        self.assertTrue(minted["hasPayload"])
        self.assertTrue(minted["url"].startswith("formularly://open?token="))

        status, _, resolved = self.http.request("GET", "/api/open/resolve?token=" + minted["token"])
        self.assertEqual(status, 200)
        self.assertFalse(resolved["consumed"])
        status, _, resolved_post = self.http.request("POST", "/api/open/resolve", {"token": minted["token"]})
        self.assertEqual(status, 200)
        self.assertEqual(resolved_post["equationId"], EQ)

        status, _, consumed = self.http.request("POST", "/api/open/consume", {"token": minted["token"]})
        self.assertEqual(status, 200)
        self.assertEqual(consumed["equationId"], EQ)
        self.assertEqual(consumed["document"], "paper.docx")
        self.assertEqual(consumed["payload"]["latex"], "x^2")
        self.assertEqual(self.events, [EQ])

        status, _, replay = self.http.request("POST", "/api/open/consume", {"token": minted["token"]})
        self.assertEqual(status, 410)
        self.assertEqual(replay["code"], "already_consumed")

        status, _, active = self.http.request("GET", "/api/open/active")
        self.assertEqual(status, 200)
        self.assertEqual(active["active"]["equationId"], EQ)
        self.assertEqual(active["openMode"], "panel")

    def test_mode_and_active_endpoints(self):
        status, _, data = self.http.request("POST", "/api/open/mode", {"mode": "window"})
        self.assertEqual((status, data["openMode"]), (200, "window"))
        self.assertEqual(self.http.request("GET", "/api/open/mode")[2]["openMode"], "window")
        status, _, data = self.http.request("POST", "/api/open/mode", {"mode": "fullscreen"})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "invalid_mode")

        status, _, data = self.http.request("POST", "/api/open/active", {"equationId": EQ, "rev": "4", "mode": "panel"})
        self.assertEqual(status, 200)
        self.assertEqual(data["active"]["rev"], 4)
        self.assertEqual(data["active"]["mode"], "panel")
        status, _, data = self.http.request("POST", "/api/open/active", {"clear": True})
        self.assertEqual(status, 200)
        self.assertIsNone(data["active"])
        status, _, data = self.http.request("POST", "/api/open/active", {"equationId": "bad id"})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "invalid_field")

    def test_error_cases(self):
        self.assertEqual(self.http.request("GET", "/api/open/nope")[0], 404)
        self.assertEqual(self.http.request("GET", "/api/open/consume")[0], 404)
        status, _, data = self.http.request("POST", "/api/open/request", {"id": "bad id"})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "invalid_field")
        status, _, data = self.http.request("POST", "/api/open/request", {})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "missing_equation_id")
        status, _, data = self.http.request("POST", "/api/open/consume", {"token": "not-a-token"})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "malformed")
        status, _, data = self.http.request("POST", "/api/open/consume", {})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "missing_token")
        status, _, data = self.http.request("POST", "/api/open/request", body=b"{broken json")
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "bad_request")
        status, _, data = self.http.request("POST", "/api/open/request", body=b"[]")
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "bad_request")
        minted = self.http.request("POST", "/api/open/request", {"id": EQ})[2]["token"]
        status, _, data = self.http.request("POST", "/api/open/consume", {"token": minted, "equationId": "eq_OTHER0000000"})
        self.assertEqual(status, 409)
        self.assertEqual(data["code"], "equation_mismatch")

    def test_pending_and_cancel_endpoints(self):
        pending = PendingStore()
        pending.append({"token": "fq1.a.b", "equationId": EQ, "expiresAt": 9_999_999_999})
        status, _, data = self.http.request("GET", "/api/open/pending")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["pending"]), 1)
        status, _, data = self.http.request("POST", "/api/open/pending/take")
        self.assertEqual(len(data["taken"]), 1)
        self.assertEqual(self.http.request("GET", "/api/open/pending")[2]["pending"], [])
        pending.append({"token": "fq1.c.d", "equationId": EQ, "expiresAt": 9_999_999_999})
        status, _, data = self.http.request("POST", "/api/open/pending/clear")
        self.assertEqual((status, data["cleared"]), (200, 1))

        minted = self.http.request("POST", "/api/open/request", {"equationId": EQ})[2]
        status, _, data = self.http.request("POST", "/api/open/cancel", {"token": minted["token"]})
        self.assertEqual(status, 200)
        self.assertTrue(data["cancelled"])
        self.assertEqual(self.http.request("POST", "/api/open/consume", {"token": minted["token"]})[0], 410)

    def test_origin_and_host_checks(self):
        # Allowed local origin gets CORS headers; preflight succeeds.
        status, headers, data = self.http.request("POST", "/api/open/request", {"equationId": EQ},
                                                  {"Origin": "http://localhost:3000"})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://localhost:3000")
        status, headers, _ = self.http.request("OPTIONS", "/api/open/request", None,
                                               {"Origin": "https://localhost:8443", "Access-Control-Request-Method": "POST"})
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://localhost:8443")
        self.assertIn("POST", headers.get("access-control-allow-methods", ""))
        # Foreign origin is refused for POST and preflight.
        status, headers, data = self.http.request("POST", "/api/open/request", {"equationId": EQ},
                                                  {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "forbidden")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(self.http.request("OPTIONS", "/api/open/request", None,
                                           {"Origin": "https://evil.example"})[0], 403)
        # Missing Origin is fine (command line clients); non-local Host is not.
        self.assertEqual(self.http.request("POST", "/api/open/request", {"equationId": EQ})[0], 200)
        status, _, data = self.http.request("GET", "/api/open/health", None, {"Host": "evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "forbidden")
        self.assertEqual(self.http.request("GET", "/api/open/health", None, {"Host": f"localhost:{self.port}"})[0], 200)
        # Restricting allowed origins is honoured.
        self.store.update(allowedOrigins=["https://app.example"])
        self.assertEqual(self.http.request("POST", "/api/open/request", {"equationId": EQ},
                                           {"Origin": "http://localhost:3000"})[0], 403)
        self.assertEqual(self.http.request("POST", "/api/open/request", {"equationId": EQ},
                                           {"Origin": "https://app.example"})[0], 200)

    def test_launch_without_instance_records_pending_and_returns_web_url(self):
        status, _, data = self.http.request("POST", "/api/open/launch", {
            "equationId": EQ, "document": "a.docx", "mode": "window", "payload": {"ast": {"type": "math"}},
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertFalse(data["launched"])
        self.assertEqual(data["via"], "pending")
        self.assertIn("#open=" + data["token"], data["webUrl"])
        pending = PendingStore().list()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["equationId"], EQ)
        status, _, consumed = self.http.request("POST", "/api/open/consume", {"token": data["token"]})
        self.assertEqual(status, 200)
        self.assertEqual(consumed["payload"], {"ast": {"type": "math"}})
        self.assertEqual(PendingStore().list(), [])

    def test_launch_uses_launcher_callback(self):
        launched = []
        api = OpenApi(broker=self.broker, settings_store=self.store, launcher=lambda req: launched.append(req["webUrl"]))
        status, payload = api.handle("POST", "/api/open/launch", {"equationId": EQ, "mode": "panel"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["launched"])
        self.assertEqual(payload["via"], "launcher")
        self.assertEqual(len(launched), 1)
        self.assertIn("#open=", launched[0])

        def broken(_req):
            raise RuntimeError("no browser")

        api_broken = OpenApi(broker=self.broker, settings_store=self.store, launcher=broken)
        status, payload = api_broken.handle("POST", "/api/open/launch", {"equationId": EQ})
        self.assertEqual(status, 502)
        self.assertEqual(payload["code"], "launch_failed")

    def test_launch_forwards_to_running_instance(self):
        focus_events = []
        instance = InstanceServer(
            lambda req: self.broker.handle_instance_request(req, focus=lambda res: focus_events.append(res))
        ).start()
        self.addCleanup(instance.stop)
        status, _, data = self.http.request("POST", "/api/open/launch", {"equationId": EQ, "rev": 2, "mode": "window"})
        self.assertEqual(status, 200)
        self.assertFalse(data["launched"])
        self.assertEqual(data["via"], "instance")
        self.assertTrue(data["focused"])
        self.assertEqual(len(focus_events), 1)
        self.assertEqual(focus_events[0]["equationId"], EQ)
        self.assertEqual(focus_events[0]["mode"], "window")
        self.assertEqual(self.broker.active()["active"]["equationId"], EQ)
        self.assertEqual(PendingStore().list(), [])
        # The forwarded token was consumed by the instance.
        status, _, replay = self.http.request("POST", "/api/open/consume", {"token": data["token"]})
        self.assertEqual(status, 410)

    def test_start_instance_server_helper(self):
        from equation_editor.eqopen.server_api import start_instance_server
        focused = []
        stopped = []
        instance = start_instance_server(
            self.broker, focus=lambda result: focused.append(result),
            on_shutdown=lambda: stopped.append(True))
        self.addCleanup(instance.stop)
        minted = self.http.request("POST", "/api/open/request", {"equationId": EQ})[2]
        from equation_editor.eqopen.instance import send_to_instance
        response = send_to_instance({"action": "open", "token": minted["token"]})
        self.assertTrue(response["ok"])
        self.assertEqual(focused[0]["equationId"], EQ)
        shutdown = send_to_instance({"action": "shutdown"})
        self.assertEqual(shutdown, {"ok": True, "stopping": True, "pid": shutdown["pid"]})
        self.assertEqual(stopped, [True])

    def test_launch_respects_reuse_instance_setting(self):
        stopped = []
        from equation_editor.eqopen.server_api import start_instance_server
        instance = start_instance_server(self.broker, on_shutdown=lambda: stopped.append(True))
        self.addCleanup(instance.stop)
        self.store.update(reuseInstance=False)
        status, _, data = self.http.request("POST", "/api/open/launch", {"equationId": EQ})
        self.assertEqual(status, 200)
        self.assertEqual(data["via"], "pending")
        self.assertFalse(data["launched"])
        self.assertEqual(len(PendingStore().list()), 1)

    def test_api_for_is_singleton_per_handler_class(self):
        class Dummy:
            pass

        first = api_for(Dummy)
        self.assertIs(api_for(Dummy), first)
        custom = OpenApi(broker=self.broker, settings_store=self.store)
        install(Dummy, custom)
        self.assertIs(api_for(Dummy), custom)
        install(Dummy, custom)
        self.assertIs(api_for(Dummy), custom)


class TestServerIntegration(unittest.TestCase):
    def test_existing_editor_handler_serves_open_routes_and_static_app(self):
        repo = repo_root()
        server_file = repo / "equation_editor" / "server.py"
        if not server_file.exists():
            self.skipTest("repository package is not available above the test directory")
        if str(repo) not in sys.path:
            sys.path.insert(0, str(repo))
        from equation_editor.server import EditorHandler, make_server

        workdir = make_workdir(self)
        with isolated_env(workdir):
            codec = TokenCodec(generate_key())
            store = SettingsStore()
            api = OpenApi(broker=OpenBroker(codec=codec, settings_store=store), settings_store=store)
            install(EditorHandler, api)
            server = make_server("127.0.0.1", 0, quiet=True)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                http = HttpClient(port)
                status, headers, data = http.request("GET", "/api/health")
                self.assertEqual(status, 200)
                self.assertEqual(data["name"], "Formularly")
                status, _, data = http.request("GET", "/api/open/health")
                self.assertEqual(status, 200)
                self.assertEqual(data["service"], "eqopen")
                status, _, minted = http.request("POST", "/api/open/request", {"equationId": EQ, "rev": 1})
                self.assertEqual(status, 200)
                self.assertEqual(minted["equationId"], EQ)
                status, _, consumed = http.request("POST", "/api/open/consume", {"token": minted["token"]})
                self.assertEqual(status, 200)
                self.assertEqual(consumed["equationId"], EQ)
                status, headers, body = http.request("GET", "/")
                self.assertEqual(status, 200)
                self.assertIn("text/html", headers.get("content-type", ""))
                self.assertIn(b"Formularly", body if isinstance(body, bytes) else str(body).encode())
                status, _, data = http.request("POST", "/api/tools/call", {"name": "latex_to_equation", "arguments": {"latex": "x^2"}})
                self.assertEqual(status, 200)
                self.assertIn("result", data)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
