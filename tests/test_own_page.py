"""Own-page checks for the local API (foreign Origin, foreign Host, missing
Origin) on representative mutating and data-revealing routes."""
from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.eq_library import EquationLibrary  # noqa: E402
from equation_editor.eq_library.http_api import make_library_server  # noqa: E402
from equation_editor import mcp_server  # noqa: E402
from equation_editor.server import make_server  # noqa: E402


def raw_request(port: int, method: str, path: str, headers=None, body: bytes | None = None,
                *, host: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    merged = dict(headers or {})
    if host is not None:
        merged["Host"] = host
    elif "Host" not in merged:
        merged["Host"] = f"127.0.0.1:{port}"
    try:
        conn.request(method, path, body=body, headers=merged)
        response = conn.getresponse()
        raw = response.read()
    finally:
        conn.close()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        payload = None
    return response.status, payload, raw


class _ServerCase(unittest.TestCase):
    server_factory = None

    @classmethod
    def setUpClass(cls):
        cls.srv = cls.server_factory()
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=5)


class ServerOwnPageTests(_ServerCase):
    server_factory = staticmethod(lambda: make_server("127.0.0.1", 0, quiet=True))

    def assert_forbidden_origin(self, status, payload, raw, context):
        self.assertEqual(status, 403, f"{context}: {raw[:200]!r}")
        self.assertIsNotNone(payload, f"{context}: {raw[:200]!r}")
        self.assertEqual(payload.get("code"), "forbidden_origin", context)

    def test_refused_and_unknown_posts_always_get_their_reply(self):
        # A reply sent before the request body is read must still reach the
        # client: the server reads the unread body after replying, otherwise
        # Windows resets the connection (error 10053) and the reply is lost.
        body = json.dumps({"latex": "x^2", "pad": "y" * 2000}).encode()
        for i in range(100):
            status, payload, raw = raw_request(self.port, "POST", "/api/export/svg",
                                               {"Content-Type": "application/json"}, body)
            self.assert_forbidden_origin(status, payload, raw, f"refused POST {i}")
            status, _payload, raw = raw_request(self.port, "POST", "/api/objects/nope",
                                                {"Content-Type": "application/json", "X-Formularly-Client": "local"}, body)
            self.assertEqual(status, 404, f"unknown POST {i}: {raw[:120]!r}")

    def test_foreign_origin_is_refused(self):
        origin = {"Origin": "https://evil.example"}
        cases = [
            ("POST", "/api/tools/call", {**origin, "Content-Type": "application/json"},
             json.dumps({"name": "molar_mass", "arguments": {"formula": "H2O"}}).encode()),
            ("POST", "/api/export/svg", {**origin, "Content-Type": "application/json"},
             json.dumps({"latex": "x^2"}).encode()),
            ("GET", "/api/presets", origin, None),
            ("GET", "/api/tools", origin, None),
            ("GET", "/api/health", origin, None),
            ("POST", "/api/collab/demo-room", {**origin, "Content-Type": "application/json"},
             json.dumps({"type": "state", "doc": {"type": "math", "children": []}, "sender": "x"}).encode()),
        ]
        for method, path, headers, body in cases:
            with self.subTest(method=method, path=path):
                status, payload, raw = raw_request(self.port, method, path, headers, body)
                self.assert_forbidden_origin(status, payload, raw, f"foreign Origin {method} {path}")

    def test_foreign_host_is_refused(self):
        origin = {"Origin": self.base}
        for host in ("evil.example", f"127.0.0.1:{self.port + 1}"):
            with self.subTest(host=host):
                status, payload, raw = raw_request(self.port, "GET", "/api/presets", origin, host=host)
                self.assertEqual(status, 403, f"Host {host}: {raw[:200]!r}")
                self.assertEqual(payload.get("code"), "host_not_allowed")

    def test_missing_origin_is_refused_without_same_origin_marker(self):
        cases = [
            ("POST", "/api/export/svg", {"Content-Type": "application/json"}, json.dumps({"latex": "x^2"}).encode()),
            ("POST", "/api/tools/call", {"Content-Type": "application/json"},
             json.dumps({"name": "molar_mass", "arguments": {"formula": "H2O"}}).encode()),
            ("GET", "/api/presets", {}, None),
            ("GET", "/api/tools", {}, None),
            ("GET", "/api/health", {}, None),
        ]
        for method, path, headers, body in cases:
            with self.subTest(method=method, path=path):
                status, payload, raw = raw_request(self.port, method, path, headers, body)
                self.assert_forbidden_origin(status, payload, raw, f"missing Origin {method} {path}")
        # Missing Origin with a foreign Referer or cross-site Sec-Fetch-Site.
        for headers in ({"Referer": "https://evil.example/page"}, {"Sec-Fetch-Site": "cross-site"}):
            status, payload, raw = raw_request(self.port, "GET", "/api/presets", headers)
            self.assert_forbidden_origin(status, payload, raw, f"missing Origin + {headers}")

    def test_same_origin_browser_requests_pass(self):
        origin_post = {"Origin": self.base, "Content-Type": "application/json"}
        status, payload, raw = raw_request(
            self.port, "POST", "/api/export/svg", origin_post, json.dumps({"latex": "x^2"}).encode())
        self.assertEqual(status, 200, raw[:200])
        self.assertIn(b"<svg", raw[:400])
        status, payload, raw = raw_request(
            self.port, "POST", "/api/tools/call", origin_post,
            json.dumps({"name": "molar_mass", "arguments": {"formula": "H2O"}}).encode())
        self.assertEqual(status, 200, raw[:200])
        self.assertTrue(payload["ok"])
        # Same-origin GET carries no Origin; Referer / Sec-Fetch-Site show it.
        for headers in (
            {"Referer": self.base + "/index.html", "Sec-Fetch-Site": "same-origin"},
            {"Sec-Fetch-Site": "same-origin"},
            {"Sec-Fetch-Site": "none"},
        ):
            status, payload, raw = raw_request(self.port, "GET", "/api/presets", headers)
            self.assertEqual(status, 200, f"{headers}: {raw[:200]!r}")
            self.assertTrue(payload["ok"])
        # Explicit local-client marker for command line, desktop shell and tests.
        status, payload, raw = raw_request(
            self.port, "GET", "/api/tools", {"X-Formularly-Client": "local"})
        self.assertEqual(status, 200, raw[:200])


class McpOwnPageTests(_ServerCase):
    server_factory = staticmethod(lambda: mcp_server.make_http_server("127.0.0.1", 0))

    def test_mcp_http_requires_own_page(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
        json_type = {"Content-Type": "application/json"}
        status, payload, raw = raw_request(
            self.port, "POST", "/mcp", {**json_type, "Origin": "https://evil.example"}, body)
        self.assertEqual(status, 403, raw[:200])
        self.assertEqual(payload.get("code"), "forbidden_origin")
        status, payload, raw = raw_request(self.port, "POST", "/mcp", json_type, body)
        self.assertEqual(status, 403, raw[:200])
        self.assertEqual(payload.get("code"), "forbidden_origin")
        status, payload, raw = raw_request(
            self.port, "GET", "/tools", {"Origin": self.base}, host="evil.example")
        self.assertEqual(status, 403, raw[:200])
        self.assertEqual(payload.get("code"), "host_not_allowed")
        status, payload, raw = raw_request(
            self.port, "POST", "/mcp", {**json_type, "Origin": self.base}, body)
        self.assertEqual(status, 200, raw[:200])
        self.assertEqual(len(payload["result"]["tools"]), len(mcp_server.TOOLS))
        status, payload, raw = raw_request(
            self.port, "GET", "/health", {"Referer": self.base + "/index.html", "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200, raw[:200])


class LibraryOwnPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="formularly-own-page-lib-")
        library = EquationLibrary(Path(cls.tmp.name) / "lib")
        cls.srv = make_library_server(library, host="127.0.0.1", port=0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def test_library_routes_require_own_page(self):
        record = {
            "id": "eq_ownpage0001",
            "kind": "display",
            "ast": {"version": 1, "type": "math", "children": [{"type": "char", "value": "x"}]},
            "latex": "x",
            "title": "Own page",
            "category": "Algebra",
            "description": "Own-page check",
            "tags": ["Algebra"],
        }
        body = json.dumps(record).encode()
        json_type = {"Content-Type": "application/json"}
        # Reads and writes refuse a foreign Origin and a missing Origin.
        for method, path, headers, payload in [
            ("GET", "/api/library/equations", {"Origin": "https://evil.example"}, None),
            ("POST", "/api/library/equations", {**json_type, "Origin": "https://evil.example"}, body),
            ("POST", "/api/library/equations", json_type, body),
            ("GET", "/api/library/equations", {}, None),
        ]:
            status, data, raw = raw_request(self.port, method, path, headers, payload)
            self.assertEqual(status, 403, f"{method} {path}: {raw[:200]!r}")
            self.assertEqual(data.get("code"), "forbidden_origin")
        status, data, raw = raw_request(
            self.port, "GET", "/api/library/equations",
            {"Origin": self.base}, host="evil.example")
        self.assertEqual(status, 403)
        self.assertEqual(data.get("code"), "host_not_allowed")
        # Same-origin browser write (Origin on POST) and GET (Referer) pass.
        status, data, raw = raw_request(
            self.port, "POST", "/api/library/equations", {**json_type, "Origin": self.base}, body)
        self.assertEqual(status, 201, raw[:200])
        self.assertTrue(data["ok"])
        status, data, raw = raw_request(
            self.port, "GET", "/api/library/equations",
            {"Referer": self.base + "/index.html", "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200, raw[:200])
        status, data, raw = raw_request(
            self.port, "GET", "/api/library/equations", {"X-Formularly-Client": "local"})
        self.assertEqual(status, 200, raw[:200])


if __name__ == "__main__":
    unittest.main(verbosity=2)
