"""Tests for HTTP caching, service-worker versioning and cross-platform PNG export.

These checks cover the static-asset cache instructions served by the local HTTP
server, the service worker cache name/update strategy, and the built-in
pure-Python PNG rasteriser used when ``rsvg-convert`` or CairoSVG are absent.
"""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from equation_editor import __version__ as PACKAGE_VERSION  # noqa: E402
from equation_editor import documents  # noqa: E402
from equation_editor.eqbridge import render as fallback_render  # noqa: E402
from equation_editor.eqrender import render as eqrender  # noqa: E402
from equation_editor.eqrender.raster import (  # noqa: E402
    decode_png,
    parse_path,
    parse_transform,
    rasterize_svg_python,
)


from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-export-png-test-")


def _ink_stats(png: bytes):
    width, height, channels, pixels = decode_png(png)
    ink = 0
    soft = 0
    alpha_index = channels - 1 if channels == 4 else None
    step = channels
    for i in range(0, len(pixels), step):
        alpha = pixels[i + alpha_index] if alpha_index is not None else 255
        if alpha > 0:
            ink += 1
        if 0 < alpha < 255:
            soft += 1
    return width, height, ink, soft


def _sample_svg(latex: str = r"\frac{a}{b} + x^2") -> str:
    return documents.render_equation_svg(latex=latex, png=False)["svg"]


class TestPurePythonRaster(unittest.TestCase):
    def test_png_signature_dimensions_and_ink(self):
        svg = _sample_svg()
        png = rasterize_svg_python(svg.encode("utf-8"), dpi=300)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height, ink, soft = _ink_stats(png)
        self.assertGreater(width, 20)
        self.assertGreater(height, 10)
        self.assertGreater(ink, 200)
        self.assertGreater(soft, 0, "edges should be anti-aliased")

    def test_dimensions_match_renderer_metrics(self):
        res = documents.render_equation_svg(latex=r"x^2 + y^2 = z^2", png=True,
                                            png_backend="python")
        self.assertTrue(res["png"].startswith(b"\x89PNG\r\n\x1a\n"))
        width, height, ink, _soft = _ink_stats(res["png"])
        expected_w = max(1, int(round(res["width_pt"] / 72.0 * 300)))
        expected_h = max(1, int(round(res["height_pt"] / 72.0 * 300)))
        self.assertEqual((width, height), (expected_w, expected_h))
        self.assertGreater(ink, 100)

    def test_render_is_deterministic(self):
        svg = _sample_svg(r"\int_0^1 x^2 \, dx").encode("utf-8")
        first = rasterize_svg_python(svg, dpi=150)
        second = rasterize_svg_python(svg, dpi=150)
        self.assertEqual(first, second)

    def test_glyph_counter_stays_hollow(self):
        svg = _sample_svg("0").encode("utf-8")
        png = rasterize_svg_python(svg, dpi=300)
        width, height, channels, pixels = decode_png(png)
        self.assertEqual(channels, 4)
        xs, ys = [], []
        for y in range(height):
            for x in range(width):
                if pixels[(y * width + x) * 4 + 3] > 32:
                    xs.append(x)
                    ys.append(y)
        self.assertTrue(xs, "glyph produced no ink")
        cx = (min(xs) + max(xs)) // 2
        cy = (min(ys) + max(ys)) // 2
        centre_alpha = pixels[(cy * width + cx) * 4 + 3]
        self.assertLess(centre_alpha, 32, "the counter of 0 must stay transparent")

    def test_rect_and_path_svg_subset(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="20pt" height="10pt" '
            'viewBox="0 0 20 10"><g fill="#ff0000">'
            '<rect x="0" y="0" width="10" height="10"/>'
            '<path d="M10 0 H20 V10 H10 Z"/>'
            "</g></svg>"
        )
        png = rasterize_svg_python(svg, dpi=72, width_px=20, height_px=10)
        width, height, channels, pixels = decode_png(png)
        self.assertEqual((width, height, channels), (20, 10, 4))
        idx = (5 * width + 5) * 4
        self.assertEqual(tuple(pixels[idx:idx + 4]), (255, 0, 0, 255))
        idx = (5 * width + 15) * 4
        self.assertEqual(tuple(pixels[idx:idx + 4]), (255, 0, 0, 255))

    def test_opaque_background_option(self):
        svg = _sample_svg("x").encode("utf-8")
        png = rasterize_svg_python(svg, dpi=96, background="#ffffff")
        _w, _h, channels, pixels = decode_png(png)
        self.assertEqual(channels, 4)
        self.assertTrue(all(pixels[i] == 255 for i in range(3, len(pixels), 4)))
        colours = {tuple(pixels[i:i + 4]) for i in range(0, len(pixels), 4)}
        self.assertIn((255, 255, 255, 255), colours)
        self.assertTrue(any(c[0] < 200 for c in colours), "glyph ink missing")

    def test_path_and_transform_parsing(self):
        contours = parse_path("M0 0 L10 0 Q15 0 15 5 Z")
        self.assertEqual(len(contours), 1)
        self.assertEqual(contours[0][0], contours[0][-1])
        self.assertIn((15.0, 5.0), contours[0])
        rel = parse_path("m2 2 l4 0 v4 h-4 z")
        self.assertEqual(len(rel), 1)
        self.assertIn((6.0, 6.0), rel[0])
        m = parse_transform("translate(10 20) scale(2 -2)")
        self.assertEqual((m[0] * 1.0 + m[2] * 2.0 + m[4], m[1] * 1.0 + m[3] * 2.0 + m[5]),
                         (12.0, 16.0))

    def test_auto_backend_falls_back_to_python(self):
        svg = _sample_svg().encode("utf-8")
        original = eqrender._find_rsvg
        eqrender._find_rsvg = lambda: None
        try:
            with mock.patch.dict(sys.modules, {"cairosvg": None}):
                png = eqrender.rasterize_svg(svg, dpi=150)
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            _w, _h, ink, _soft = _ink_stats(png)
            self.assertGreater(ink, 50)
            with self.assertRaises(RuntimeError):
                eqrender.rasterize_svg(svg, dpi=150, backend="rsvg")
        finally:
            eqrender._find_rsvg = original


class TestFallbackImages(unittest.TestCase):
    def test_eqbridge_render_png_uses_layout_engine(self):
        original = fallback_render._matplotlib
        fallback_render._matplotlib = lambda: None
        try:
            img = fallback_render.render_png(r"\frac{a}{b}", dpi=220)
        finally:
            fallback_render._matplotlib = original
        self.assertTrue(img.data.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height, ink, soft = _ink_stats(img.data)
        self.assertEqual((img.width_px, img.height_px), (width, height))
        self.assertGreater(ink, 50)
        self.assertGreater(soft, 0)
        self.assertGreater(height, width, "stacked fraction should be taller than wide")

    def test_eqbridge_render_svg_uses_layout_engine(self):
        original = fallback_render._matplotlib
        fallback_render._matplotlib = lambda: None
        try:
            img = fallback_render.render_svg("x^2")
        finally:
            fallback_render._matplotlib = original
        self.assertIn(b"<svg", img.data)
        self.assertIn(b"<path", img.data)

    def test_docx_and_pptx_fallback_pngs_have_glyphs(self):
        for builder, media_prefix in ((documents.build_docx, "word/media/"),
                                      (documents.build_pptx, "ppt/media/")):
            res = builder("Fallback check", [{"latex": r"\frac{a}{b}"}],
                          {"render_fallback": True})
            self.assertEqual(res["validation"]["errors"], [])
            with zipfile.ZipFile(io.BytesIO(res["bytes"])) as zf:
                names = [n for n in zf.namelist()
                         if n.startswith(media_prefix) and n.endswith(".png")]
                self.assertTrue(names, f"no PNG fallback in {builder.__name__}")
                png = zf.read(names[0])
            _w, _h, ink, soft = _ink_stats(png)
            self.assertGreater(ink, 50)
            self.assertGreater(soft, 0)


class TestHttpCacheHeaders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from equation_editor.server import make_server
        cls.srv = make_server("127.0.0.1", 0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def _request(self, path, headers=None, method="GET", payload=None):
        data = None
        req_headers = dict(headers or {})
        req_headers.setdefault("X-Formularly-Client", "local")
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data,
                                     headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers.items()), exc.read()

    def test_static_assets_are_revalidated(self):
        for path in ("/", "/index.html", "/sw.js", "/js/app.js",
                     "/styles/main.css", "/app/js/core/omml.js"):
            status, headers, body = self._request(path)
            self.assertEqual(status, 200, path)
            lowered = {k.lower(): v for k, v in headers.items()}
            self.assertEqual(lowered.get("cache-control"), "no-cache", path)
            self.assertIn("etag", lowered, path)
            self.assertIn("last-modified", lowered, path)
            self.assertTrue(body, path)

    def test_conditional_requests_return_304(self):
        _status, headers, _body = self._request("/js/app.js")
        lowered = {k.lower(): v for k, v in headers.items()}
        etag = lowered["etag"]
        last_modified = lowered["last-modified"]
        status, headers304, body = self._request("/js/app.js", {"If-None-Match": etag})
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")
        self.assertEqual({k.lower(): v for k, v in headers304.items()}
                         .get("cache-control"), "no-cache")
        status, _h, body = self._request("/js/app.js", {"If-Modified-Since": last_modified})
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")
        status, _h, body = self._request("/js/app.js", {"If-None-Match": '"stale"'})
        self.assertEqual(status, 200)
        self.assertTrue(body)

    def test_api_responses_are_not_stored(self):
        status, headers, body = self._request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual({k.lower(): v for k, v in headers.items()}.get("cache-control"),
                         "no-store")
        health = json.loads(body.decode("utf-8"))
        self.assertTrue(health["ok"])
        self.assertTrue(health["capabilities"]["png"])
        self.assertIn(health["capabilities"]["png_backend"], ("python", "rsvg"))
        status, headers, _body = self._request("/api/export/svg", method="POST",
                                               payload={"latex": r"\frac{a}{b}"})
        self.assertEqual(status, 200)
        self.assertEqual({k.lower(): v for k, v in headers.items()}.get("cache-control"),
                         "no-store")

    def test_service_worker_cache_version_and_update_mode(self):
        sw = (ROOT / "app" / "sw.js").read_text(encoding="utf-8")
        app_js = (ROOT / "app" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn(f"const CACHE = 'formularly-v{PACKAGE_VERSION}';", sw)
        self.assertIn("updateViaCache: 'none'", app_js)
        self.assertIn("cache: 'no-cache'", sw)
        self.assertIn("res.ok", sw)
        self.assertIn("caches.keys()", sw)
        self.assertIn("url.pathname.startsWith('/api/')", sw)
        self.assertNotIn("addAll(", sw)


class TestServerPngWithoutExternalTools(unittest.TestCase):
    def test_export_png_works_without_rsvg_or_cairosvg(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as td:
            shadow = Path(td) / "shadow"
            shadow.mkdir()
            (shadow / "cairosvg.py").write_text(
                "raise ImportError('cairosvg is disabled for this check')\n",
                encoding="utf-8")
            env = dict(os.environ)
            path_parts = [p for p in env.get("PATH", "").split(os.pathsep)
                          if p and not (Path(p) / "rsvg-convert").is_file()]
            env["PATH"] = os.pathsep.join(path_parts)
            # Keep every Formularly location and the platform fallbacks inside
            # this test's temporary folder. The original user site stays
            # importable so optional Python packages are not hidden.
            import site as _site
            original_user_sites = []
            try:
                _user_site = _site.getusersitepackages()
                if _user_site and os.path.isdir(_user_site):
                    original_user_sites.append(_user_site)
            except Exception:
                pass
            isolated = Path(td) / "isolated"
            env.update({
                "FORMULARLY_HOME": str(isolated / "state"),
                "FORMULARLY_RUNTIME_DIR": str(isolated / "runtime"),
                "FORMULARLY_TLS_DIR": str(isolated / "tls"),
                "FORMULARLY_TEMP_DIR": str(isolated / "tmp"),
                "FORMULARLY_CONFIG_DIR": str(isolated / "config"),
                "FORMULARLY_DATA_DIR": str(isolated / "data"),
                "FORMULARLY_CACHE_DIR": str(isolated / "cache"),
                "FORMULARLY_LOG_DIR": str(isolated / "logs"),
                "HOME": str(isolated / "home"),
                "USERPROFILE": str(isolated / "home"),
                "LOCALAPPDATA": str(isolated / "local"),
                "APPDATA": str(isolated / "roaming"),
                "XDG_DATA_HOME": str(isolated / "xdg-data"),
                "XDG_CONFIG_HOME": str(isolated / "xdg-config"),
                "XDG_CACHE_HOME": str(isolated / "xdg-cache"),
                "XDG_STATE_HOME": str(isolated / "xdg-state"),
                "XDG_RUNTIME_DIR": str(isolated / "xdg-runtime"),
                "TMPDIR": str(isolated / "system-tmp"),
                "TEMP": str(isolated / "system-tmp"),
                "TMP": str(isolated / "system-tmp"),
            })
            py_path = [str(shadow), str(ROOT), *original_user_sites]
            if env.get("PYTHONPATH"):
                py_path.append(env["PYTHONPATH"])
            env["PYTHONPATH"] = os.pathsep.join(py_path)
            proc = subprocess.Popen(
                [sys.executable, "-m", "equation_editor", "serve",
                 "--port", str(port), "--quiet"],
                cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            try:
                health = None
                for _ in range(120):
                    try:
                        with urllib.request.urlopen(urllib.request.Request(base + "/api/health", headers={"X-Formularly-Client": "local"}), timeout=1) as resp:
                            health = json.loads(resp.read().decode("utf-8"))
                        break
                    except Exception:
                        time.sleep(0.1)
                self.assertIsNotNone(health, "server did not start")
                self.assertEqual(health["capabilities"]["png_backend"], "python")
                req = urllib.request.Request(
                    base + "/api/export/png",
                    data=json.dumps({"latex": r"\frac{a}{b}"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-Formularly-Client": "local"})
                with urllib.request.urlopen(req, timeout=40) as resp:
                    self.assertEqual(resp.status, 200)
                    ctype = resp.headers.get("Content-Type", "")
                    png = resp.read()
                self.assertIn("image/png", ctype)
                self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                _w, _h, ink, soft = _ink_stats(png)
                self.assertGreater(ink, 50)
                self.assertGreater(soft, 0)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
            # The service may have written its instance file below the test's
            # own runtime folder, never below a real user profile.
            for untouched in (
                isolated / "home" / ".local" / "state" / "formularly",
                isolated / "home" / "Library" / "Application Support" / "Formularly",
                isolated / "local" / "Formularly",
                isolated / "roaming" / "Formularly",
                isolated / "xdg-data" / "formularly",
                isolated / "xdg-state" / "formularly",
            ):
                self.assertFalse(untouched.exists(), f"real profile path was used: {untouched}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
