"""HTTP tests for the equation library routes."""
from __future__ import annotations

import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.eq_library import EquationLibrary  # noqa: E402
from equation_editor.eq_library.http_api import LibraryHTTP, make_library_server  # noqa: E402


class HttpResponse:
    def __init__(self, status: int, headers, body: bytes):
        self.status = status
        self.headers = {key.lower(): value for key, value in headers.items()}
        self.body = body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class TestLibraryHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.library = EquationLibrary(Path(cls.tmp.name) / "lib")
        cls.api = LibraryHTTP(cls.library)
        cls.server = make_library_server(cls.api, host="127.0.0.1", port=0, quiet=True)
        cls.port = cls.server.server_address[1]
        cls.base = "http://127.0.0.1:%d" % cls.port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(10)
        cls.tmp.cleanup()

    def request(self, method: str, path: str, body=None, headers=None):
        data = None
        hdrs = dict(headers or {})
        hdrs.setdefault("X-Formularly-Client", "local")
        if body is not None:
            if isinstance(body, (dict, list)):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = body
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            resp = urllib.request.urlopen(req, timeout=15)
        except urllib.error.HTTPError as exc:
            resp = exc
        raw = resp.read()
        status = getattr(resp, "status", None) or resp.code
        return HttpResponse(status, resp.headers, raw)

    def create(self, eq_id: str, **overrides):
        record = {
            "id": eq_id,
            "kind": "display",
            "ast": {"version": 1, "type": "math", "children": [{"type": "char", "value": "x"}]},
            "latex": "x",
            "title": "Equation " + eq_id,
            "category": "Algebra",
            "description": "Example",
            "tags": ["Algebra"],
        }
        record.update(overrides)
        return self.request("POST", "/api/library/equations", record)

    def test_health_and_fallback_routes(self):
        health = self.request("GET", "/api/library/health")
        self.assertEqual(health.status, 200)
        payload = health.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["format"], "formularly.library/1")
        unknown = self.request("GET", "/api/library/nope")
        self.assertEqual(unknown.status, 404)
        self.assertEqual(unknown.json()["code"], "not_found")
        wrong_method = self.request("POST", "/api/library/health", {})
        self.assertEqual(wrong_method.status, 405)
        self.assertEqual(wrong_method.json()["code"], "method_not_allowed")
        app_health = self.request("GET", "/api/health")
        self.assertEqual(app_health.status, 200)
        self.assertTrue(app_health.json()["ok"])

    def test_create_get_and_conditional_requests(self):
        created = self.create("eq_http01", title="Quadratic", latex="x^2")
        self.assertEqual(created.status, 201)
        etag = created.headers["etag"]
        self.assertTrue(etag.startswith('"1-'))
        self.assertEqual(created.headers["location"], "/api/library/equations/eq_http01")
        payload = created.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["equation"]["id"], "eq_http01")

        fetched = self.request("GET", "/api/library/equations/eq_http01")
        self.assertEqual(fetched.status, 200)
        self.assertEqual(fetched.headers["etag"], etag)
        self.assertEqual(fetched.json()["equation"]["title"], "Quadratic")

        cached = self.request("GET", "/api/library/equations/eq_http01", headers={"If-None-Match": etag})
        self.assertEqual(cached.status, 304)
        self.assertEqual(cached.body, b"")
        self.assertEqual(cached.headers["etag"], etag)

        old = self.request("GET", "/api/library/equations/eq_http01?rev=1")
        self.assertEqual(old.status, 200)
        self.assertEqual(old.json()["equation"]["latex"], "x^2")

        missing = self.request("GET", "/api/library/equations/eq_missing")
        self.assertEqual(missing.status, 404)
        self.assertEqual(missing.json()["code"], "not_found")

        duplicate = self.create("eq_http01")
        self.assertEqual(duplicate.status, 409)
        self.assertEqual(duplicate.json()["code"], "conflict")

        bad = self.request("POST", "/api/library/equations", {"id": "eq_bad01"})
        self.assertEqual(bad.status, 400)
        self.assertEqual(bad.json()["code"], "invalid_equation")

    def test_update_preconditions_and_restore(self):
        created = self.create("eq_http02", latex="a")
        etag = created.headers["etag"]
        no_match = self.request("PUT", "/api/library/equations/eq_http02", {"latex": "b"})
        self.assertEqual(no_match.status, 428)
        body = no_match.json()
        self.assertEqual(body["code"], "precondition_required")
        self.assertEqual(body["current_etag"], etag)
        stale = self.request("PUT", "/api/library/equations/eq_http02", {"latex": "b"}, headers={"If-Match": '"9-0000000000000000"'})
        self.assertEqual(stale.status, 412)
        self.assertEqual(stale.json()["code"], "precondition_failed")
        self.assertEqual(stale.json()["current_etag"], etag)

        updated = self.request("PUT", "/api/library/equations/eq_http02", {"latex": "b"}, headers={"If-Match": etag})
        self.assertEqual(updated.status, 200)
        new_etag = updated.headers["etag"]
        self.assertNotEqual(new_etag, etag)
        self.assertEqual(updated.json()["equation"]["rev"], 2)

        wrapped = self.request(
            "PUT",
            "/api/library/equations/eq_http02",
            {"equation": {"latex": "c"}, "if_match": new_etag},
        )
        self.assertEqual(wrapped.status, 200)
        third_etag = wrapped.headers["etag"]
        self.assertEqual(wrapped.json()["equation"]["rev"], 3)

        history = self.request("GET", "/api/library/equations/eq_http02/history")
        self.assertEqual(history.status, 200)
        revisions = history.json()["revisions"]
        self.assertEqual([item["rev"] for item in revisions], [1, 2, 3])
        self.assertTrue(revisions[-1]["current"])

        restored = self.request(
            "POST",
            "/api/library/equations/eq_http02/restore",
            {"rev": 1},
            headers={"If-Match": third_etag},
        )
        self.assertEqual(restored.status, 200)
        self.assertEqual(restored.json()["equation"]["rev"], 4)
        self.assertEqual(restored.json()["equation"]["latex"], "a")

        bad_rev = self.request("POST", "/api/library/equations/eq_http02/restore", {"rev": "abc"}, headers={"If-Match": restored.headers["etag"]})
        self.assertEqual(bad_rev.status, 400)
        self.assertEqual(bad_rev.json()["code"], "invalid_query")
        missing_rev = self.request("POST", "/api/library/equations/eq_http02/restore", {"rev": 99}, headers={"If-Match": restored.headers["etag"]})
        self.assertEqual(missing_rev.status, 404)
        self.assertEqual(missing_rev.json()["code"], "revision_not_found")

    def test_lease_flow(self):
        created = self.create("eq_http03", latex="leased")
        etag = created.headers["etag"]
        acquired = self.request("POST", "/api/library/equations/eq_http03/lease", {"owner": "desk", "ttl": 120})
        self.assertEqual(acquired.status, 200)
        token = acquired.json()["token"]
        self.assertTrue(token)
        status = self.request("GET", "/api/library/equations/eq_http03/lease")
        self.assertTrue(status.json()["active"])
        self.assertEqual(status.json()["owner"], "desk")

        blocked = self.request("PUT", "/api/library/equations/eq_http03", {"latex": "no"}, headers={"If-Match": etag})
        self.assertEqual(blocked.status, 423)
        self.assertEqual(blocked.json()["code"], "lease_held")
        other_owner = self.request("POST", "/api/library/equations/eq_http03/lease", {"owner": "laptop"})
        self.assertEqual(other_owner.status, 423)

        renewed = self.request("POST", "/api/library/equations/eq_http03/lease/renew", {"token": token, "ttl": 60})
        self.assertEqual(renewed.status, 200)
        self.assertEqual(renewed.json()["lease"]["ttl"], 60)

        saved = self.request(
            "PUT",
            "/api/library/equations/eq_http03",
            {"latex": "leased-2"},
            headers={"If-Match": etag, "X-Lease-Token": token},
        )
        self.assertEqual(saved.status, 200)
        self.assertEqual(saved.json()["equation"]["rev"], 2)

        released = self.request("DELETE", "/api/library/equations/eq_http03/lease", headers={"X-Lease-Token": token})
        self.assertEqual(released.status, 200)
        self.assertTrue(released.json()["released"])
        self.assertFalse(self.request("GET", "/api/library/equations/eq_http03/lease").json()["active"])
        saved2 = self.request("PUT", "/api/library/equations/eq_http03", {"latex": "free"}, headers={"If-Match": saved.headers["etag"]})
        self.assertEqual(saved2.status, 200)

        missing = self.request("POST", "/api/library/equations/eq_missing/lease", {"owner": "desk"})
        self.assertEqual(missing.status, 404)
        bad_token = self.request("POST", "/api/library/equations/eq_http03/lease/renew", {"token": "nope"})
        self.assertEqual(bad_token.status, 409)
        self.assertEqual(bad_token.json()["code"], "lease_invalid")

    def test_delete_flow(self):
        created = self.create("eq_http04", latex="delete-me")
        etag = created.headers["etag"]
        no_match = self.request("DELETE", "/api/library/equations/eq_http04")
        self.assertEqual(no_match.status, 428)
        stale = self.request("DELETE", "/api/library/equations/eq_http04", headers={"If-Match": '"1-0000000000000000"'})
        self.assertEqual(stale.status, 412)
        deleted = self.request("DELETE", "/api/library/equations/eq_http04", headers={"If-Match": etag})
        self.assertEqual(deleted.status, 200)
        payload = deleted.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["id"], "eq_http04")
        self.assertTrue(payload["trash"])
        gone = self.request("GET", "/api/library/equations/eq_http04")
        self.assertEqual(gone.status, 404)
        missing = self.request("DELETE", "/api/library/equations/eq_http04", headers={"If-Match": etag})
        self.assertEqual(missing.status, 404)

    def test_list_search_categories_and_tags(self):
        self.create("eq_http05", title="First", category="Physics", tags=["energy"], latex="E=mc^2")
        self.create("eq_http06", title="Second", category="Physics", tags=["energy"], latex="p=mv")
        self.create("eq_http07", title="Third", category="Algebra", tags=["roots"], latex="x^2=1")
        listing = self.request("GET", "/api/library/equations?category=Physics&limit=10")
        self.assertEqual(listing.status, 200)
        ids = {item["id"] for item in listing.json()["equations"]}
        self.assertTrue({"eq_http05", "eq_http06"} <= ids)
        self.assertNotIn("eq_http07", ids)
        self.assertNotIn("ast", listing.json()["equations"][0])
        full = self.request("GET", "/api/library/equations?category=Physics&full=1&limit=10")
        self.assertIn("ast", full.json()["equations"][0])
        page = self.request("GET", "/api/library/equations?sort=id&order=asc&limit=2&offset=0")
        self.assertEqual(page.json()["limit"], 2)
        self.assertLessEqual(len(page.json()["equations"]), 2)

        search = self.request("GET", "/api/library/search?q=" + urllib.parse.quote("Third"))
        self.assertEqual(search.status, 200)
        self.assertEqual([item["id"] for item in search.json()["results"]], ["eq_http07"])
        empty = self.request("GET", "/api/library/search?q=")
        self.assertEqual(empty.json()["total"], 0)

        categories = self.request("GET", "/api/library/categories")
        names = {item["name"] for item in categories.json()["categories"]}
        self.assertIn("Physics", names)
        tags = self.request("GET", "/api/library/tags")
        tag_names = {item["name"] for item in tags.json()["tags"]}
        self.assertIn("energy", tag_names)

        bad_limit = self.request("GET", "/api/library/equations?limit=abc")
        self.assertEqual(bad_limit.status, 400)
        self.assertEqual(bad_limit.json()["code"], "invalid_query")
        bad_sort = self.request("GET", "/api/library/equations?sort=nope")
        self.assertEqual(bad_sort.status, 400)

    def test_preview_cache_routes(self):
        content_hash = "sha256:" + "a" * 64
        png = b"\x89PNG\r\n\x1a\n" + b"payload"
        stored = self.request(
            "POST",
            "/api/library/previews",
            {"content_hash": content_hash, "fmt": "png", "params": {"dpi": 144}, "data_base64": base64.b64encode(png).decode("ascii")},
        )
        self.assertEqual(stored.status, 201)
        self.assertEqual(stored.json()["bytes"], len(png))
        query = urllib.parse.urlencode({"content_hash": content_hash, "fmt": "png", "params": json.dumps({"dpi": 144})})
        fetched = self.request("GET", "/api/library/previews?" + query)
        self.assertEqual(fetched.status, 200)
        self.assertEqual(fetched.body, png)
        self.assertEqual(fetched.headers["content-type"], "image/png")
        self.assertEqual(fetched.headers["x-content-sha256"], stored.json()["sha256"])
        missing = self.request(
            "GET",
            "/api/library/previews?" + urllib.parse.urlencode({"content_hash": content_hash, "fmt": "svg"}),
        )
        self.assertEqual(missing.status, 404)
        stats = self.request("GET", "/api/library/cache/stats")
        self.assertEqual(stats.json()["files"], 1)
        pruned = self.request("POST", "/api/library/cache/prune", {"max_bytes": 0})
        self.assertEqual(pruned.status, 200)
        self.assertEqual(pruned.json()["removed_files"], 1)
        self.assertEqual(pruned.json()["bytes"], 0)
        deleted = self.request("DELETE", "/api/library/previews?" + query)
        self.assertEqual(deleted.status, 200)
        self.assertFalse(deleted.json()["deleted"])

    def test_invalid_json_and_unicode(self):
        bad = self.request("POST", "/api/library/equations", b"{not json", headers={"Content-Type": "application/json"})
        self.assertEqual(bad.status, 400)
        self.assertEqual(bad.json()["code"], "invalid_json")
        created = self.create("eq_http08", title="Énergie αβ", latex="\\alpha + \\beta", description="Chaîne UTF-8")
        self.assertEqual(created.status, 201)
        fetched = self.request("GET", "/api/library/equations/eq_http08")
        self.assertEqual(fetched.json()["equation"]["title"], "Énergie αβ")
        search = self.request("GET", "/api/library/search?q=" + urllib.parse.quote("αβ"))
        self.assertEqual([item["id"] for item in search.json()["results"]], ["eq_http08"])

    def test_verify_routes(self):
        created = self.create("eq_http10", latex="verify-me")
        self.assertEqual(created.status, 201)
        report = self.request("GET", "/api/library/equations/eq_http10/verify")
        self.assertEqual(report.status, 200)
        payload = report.json()
        self.assertTrue(payload["ok"])
        self.assertGreaterEqual(payload["checked"], 1)
        self.assertEqual(payload["problems"], [])
        missing = self.request("GET", "/api/library/equations/eq_missing/verify")
        self.assertEqual(missing.status, 404)
        global_report = self.request("GET", "/api/library/verify")
        self.assertEqual(global_report.status, 200)
        self.assertTrue(global_report.json()["ok"])
        snapshot = created.json()["equation"]
        blob = self.request("GET", "/api/library/blobs/" + urllib.parse.quote(snapshot["snapshot_hash"], safe=""))
        self.assertEqual(blob.status, 200)
        self.assertEqual(blob.headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(json.loads(blob.body.decode("utf-8"))["id"], "eq_http10")
        missing_blob = self.request("GET", "/api/library/blobs/sha256:" + "0" * 64)
        self.assertEqual(missing_blob.status, 404)

    def test_invalid_id_path(self):
        respond = self.request("GET", "/api/library/equations/" + urllib.parse.quote("../escape", safe=""))
        self.assertEqual(respond.status, 400)
        self.assertEqual(respond.json()["code"], "invalid_id")


if __name__ == "__main__":
    unittest.main()
