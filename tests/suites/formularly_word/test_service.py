"""Tests for the local automation service and its HTTP endpoints."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from support import TestRenderer, make_png, make_svg, omml_stub, png_b64, sample_payload

from equation_editor.formularly_word import flatopc as F
from equation_editor.formularly_word import payload as P
from equation_editor.formularly_word import protocol as PR
from equation_editor.formularly_word import rendering as RND
from equation_editor.formularly_word import service as SVC


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.renderer = TestRenderer()
        self.service = SVC.AutomationService(
            Path(self.tmp.name) / "sessions",
            renderer=self.renderer,
            omml_converter=omml_stub,
        )

    def prepare(self, action="insert-inline", payload=None, **options):
        payload = payload or sample_payload(display=(action != "insert-inline"))
        body = PR.prepare_request(action, payload, **options)
        return self.service.dispatch("prepare", body)


class TestPrepare(ServiceCase):
    def test_inline_manifest_and_files(self):
        payload = sample_payload()
        result = self.prepare("insert-inline", payload)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["id"], payload.id)
        self.assertEqual(result["action"], "insert-inline")
        self.assertEqual(PR.manifest_bool(result, "inline"), True)
        self.assertEqual(PR.manifest_bool(result, "display"), False)
        self.assertEqual(result["position_half_points"], -24)
        self.assertAlmostEqual(result["width_pt"], 96.0)
        self.assertAlmostEqual(result["baseline_pt"], 12.0)
        self.assertIn(f"[eqe:v1:{payload.id}#r1]", result["alt_text"])
        for key in ("meta_xml", "svg", "png", "payload_json", "flatopc"):
            self.assertTrue(Path(result[key]).exists(), key)
        stored = P.EquationPayload.from_json(Path(result["payload_json"]).read_text(encoding="utf-8"))
        self.assertEqual(stored.ast, payload.ast)
        self.assertEqual(stored.metrics.width_pt, 96.0)
        self.assertEqual(stored.host, "word")
        self.assertEqual(P.extract_png_payload(Path(result["png"]).read_bytes()).id, payload.id)
        self.assertEqual(P.extract_svg_payload(Path(result["svg"]).read_bytes()).id, payload.id)
        meta = P.parse_meta_xml(Path(result["meta_xml"]).read_text(encoding="utf-8"))
        self.assertEqual(meta.ast, payload.ast)
        flat = F.parse_flat_opc(Path(result["flatopc"]).read_text(encoding="utf-8"))
        self.assertEqual(F.validate_flat_opc(flat), [])
        self.assertEqual(F.extract_pictures(flat)[0].recovered_payload().id, payload.id)
        self.assertEqual(self.renderer.calls[-1]["display"], False)

    def test_display_and_numbered(self):
        payload = sample_payload(display=True)
        display = self.prepare("insert-display", payload)
        self.assertTrue(display["ok"])
        self.assertEqual(display["position_half_points"], 0)
        self.assertTrue(PR.manifest_bool(display, "display"))
        self.assertFalse(PR.manifest_bool(display, "inline"))
        self.assertFalse(PR.manifest_bool(display, "numbered"))
        numbered = self.prepare("insert-numbered", payload, numbered=True)
        self.assertTrue(numbered["ok"])
        self.assertTrue(PR.manifest_bool(numbered, "numbered"))
        self.assertEqual(numbered["position_half_points"], 0)
        flat = F.parse_flat_opc(Path(numbered["flatopc"]).read_text(encoding="utf-8"))
        xml = Path(numbered["flatopc"]).read_text(encoding="utf-8")
        self.assertIn("SEQ Equation", xml)
        self.assertEqual(F.validate_flat_opc(flat), [])

    def test_supplied_images(self):
        payload = sample_payload()
        png = make_png()
        svg = make_svg()
        result = self.prepare(
            "insert-inline", payload,
            numbered=False,
            host="word",
        )
        # Re-run with explicit image data and metrics in options.
        body = PR.prepare_request("insert-inline", payload)
        body["options"].update({
            "svg_b64": png_b64(svg), "png_b64": png_b64(png),
            "metrics": {"width_pt": 80.0, "height_pt": 20.0, "baseline_pt": 4.0},
        })
        explicit = self.service.dispatch("prepare", body)
        self.assertTrue(explicit["ok"], explicit.get("error"))
        self.assertEqual(explicit["width_emu"], round(80.0 * 12700))
        self.assertEqual(explicit["position_half_points"], -8)
        self.assertEqual(P.extract_png_payload(Path(explicit["png"]).read_bytes()).id, payload.id)
        self.assertTrue(result["ok"])

    def test_supplied_images_need_metrics(self):
        payload = P.EquationPayload.new({"version": 1, "type": "math", "children": []}, latex="x")
        body = PR.prepare_request("insert-inline", payload)
        body["options"].update({"svg_b64": png_b64(make_svg()), "png_b64": png_b64(make_png())})
        result = self.service.dispatch("prepare", body)
        self.assertFalse(PR.manifest_bool(result, "ok"))
        self.assertIn("metrics", result["error"])

    def test_renderer_failure_is_reported(self):
        def broken(*args, **kwargs):
            raise RND.RenderUnavailable("renderer offline")

        service = SVC.AutomationService(Path(self.tmp.name) / "broken", renderer=broken)
        result = service.dispatch("prepare", PR.prepare_request("insert-inline", sample_payload()))
        self.assertFalse(PR.manifest_bool(result, "ok"))
        self.assertIn("renderer offline", result["error"])

    def test_bad_action_and_payload(self):
        result = self.service.dispatch("prepare", {"action": "bogus", "payload": sample_payload().to_dict()})
        self.assertFalse(PR.manifest_bool(result, "ok"))
        result2 = self.service.dispatch("prepare", {"action": "insert-inline", "payload": {"id": "bad", "ast": {}}})
        self.assertFalse(PR.manifest_bool(result2, "ok"))


class TestResolve(ServiceCase):
    def test_from_meta_xml(self):
        payload = sample_payload()
        xml = P.build_meta_xml(payload)
        result = self.service.dispatch("resolve", PR.resolve_request(
            alt_text=P.build_alt_text(payload), custom_xml=xml))
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["id"], payload.id)
        found = P.EquationPayload.from_json(Path(result["payload_json"]).read_text(encoding="utf-8"))
        self.assertEqual(found.ast, payload.ast)

    def test_from_legacy_store(self):
        payload = sample_payload()
        xml = (
            f'<meq:equations xmlns:meq="{P.LEGACY_STORE_NS}">'
            f'<meq:equation id="{payload.id}" kind="inline" rev="3"><meq:ast>'
            f"{P.canonical_json(payload.ast)}</meq:ast><meq:latex>{payload.latex}</meq:latex>"
            "</meq:equation></meq:equations>"
        )
        result = self.service.dispatch("resolve", PR.resolve_request(
            alt_text=f"x [meq:{payload.id}#r3]", custom_xml=xml))
        self.assertTrue(result["ok"])
        self.assertEqual(result["rev"], 3)

    def test_from_word_openxml(self):
        payload = sample_payload()
        flat_xml = F.build_flat_opc(payload, make_png(), make_svg(), inline=True)
        result = self.service.dispatch("resolve", PR.resolve_request(
            alt_text=P.build_alt_text(payload), word_openxml=flat_xml))
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["id"], payload.id)

    def test_from_picture_only_flat_opc(self):
        payload = sample_payload()
        flat_xml = F.build_flat_opc(payload, make_png(), make_svg(), inline=True)
        # Keep only the little that a copy/paste of the picture would preserve.
        result = self.service.dispatch("resolve", PR.resolve_request(word_openxml=flat_xml))
        self.assertTrue(result["ok"])
        self.assertEqual(result["id"], payload.id)

    def test_from_alt_text_token(self):
        payload = sample_payload()
        token = P.encode_payload_token(payload)
        result = self.service.dispatch("resolve", PR.resolve_request(
            alt_text="spoken form " + token))
        self.assertTrue(result["ok"])
        self.assertEqual(result["id"], payload.id)

    def test_path_inputs(self):
        payload = sample_payload()
        folder = Path(self.tmp.name)
        meta_path = folder / "meta.xml"
        meta_path.write_text(P.build_meta_xml(payload), encoding="utf-8")
        result = self.service.dispatch("resolve", {
            "protocol": PR.PROTOCOL, "action": "resolve-selection",
            "alt_text": P.build_alt_text(payload),
            "custom_xml_path": str(meta_path), "word_openxml_path": "",
        })
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["id"], payload.id)

    def test_missing_payload(self):
        result = self.service.dispatch("resolve", PR.resolve_request(alt_text="plain words"))
        self.assertFalse(PR.manifest_bool(result, "ok"))
        self.assertIn("no Formularly payload", result["error"])

    def test_direct_payload(self):
        payload = sample_payload(display=True)
        result = self.service.dispatch("resolve", {"payload": payload.to_dict()})
        self.assertTrue(result["ok"])
        self.assertTrue(PR.manifest_bool(result, "display"))


class TestConvert(ServiceCase):
    def test_to_omml_display(self):
        payload = sample_payload(display=True)
        result = self.service.dispatch("to-omml", PR.to_omml_request(payload, display=True))
        self.assertTrue(result["ok"], result.get("error"))
        xml = Path(result["omml"]).read_text(encoding="utf-8")
        self.assertIn("m:oMathPara", xml)
        self.assertIn("oMath", xml)
        self.assertTrue(PR.manifest_bool(result, "display"))

    def test_to_omml_inline(self):
        payload = sample_payload(display=False)
        result = self.service.dispatch("to-omml", PR.to_omml_request(payload))
        self.assertTrue(result["ok"])
        xml = Path(result["omml"]).read_text(encoding="utf-8")
        self.assertIn("m:oMath", xml)
        self.assertNotIn("m:oMathPara", xml)

    def test_to_omml_rejects_bad_converter_output(self):
        bad = SVC.AutomationService(Path(self.tmp.name) / "bad", renderer=self.renderer,
                                    omml_converter=lambda payload, display: "<not-closed")
        result = bad.dispatch("to-omml", PR.to_omml_request(sample_payload()))
        self.assertFalse(PR.manifest_bool(result, "ok"))
        self.assertIn("malformed", result["error"])
        no_math = SVC.AutomationService(Path(self.tmp.name) / "nomath", renderer=self.renderer,
                                        omml_converter=lambda payload, display: (
                                            '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'))
        result2 = no_math.dispatch("to-omml", PR.to_omml_request(sample_payload()))
        self.assertFalse(PR.manifest_bool(result2, "ok"))
        self.assertIn("no OMML", result2["error"])

    def test_to_omml_missing_converter(self):
        service = SVC.AutomationService(Path(self.tmp.name) / "none", renderer=self.renderer)
        service.omml_converter = None
        result = service.dispatch("to-omml", PR.to_omml_request(sample_payload()))
        self.assertFalse(PR.manifest_bool(result, "ok"))
        self.assertIn("not configured", result["error"])


class TestStaging(ServiceCase):
    def test_stage_and_take(self):
        payload = sample_payload()
        staged = self.service.dispatch("stage", PR.stage_request(payload, host="word"))
        self.assertTrue(staged["ok"])
        taken = self.service.dispatch("take", PR.take_request(host="word"))
        self.assertTrue(taken["ok"])
        self.assertEqual(taken["id"], payload.id)
        self.assertTrue(Path(taken["payload_json"]).exists())
        again = self.service.dispatch("take", PR.take_request(host="word"))
        self.assertFalse(PR.manifest_bool(again, "ok"))
        self.assertIn("no staged equation", again["error"])

    def test_slots_and_hosts_are_isolated(self):
        p1 = sample_payload()
        p2 = sample_payload()
        self.service.dispatch("stage", PR.stage_request(p1, host="word", slot="one"))
        self.service.dispatch("stage", PR.stage_request(p2, host="word", slot="two"))
        t1 = self.service.dispatch("take", PR.take_request(host="word", slot="one"))
        t2 = self.service.dispatch("take", PR.take_request(host="word", slot="two"))
        self.assertEqual(t1["id"], p1.id)
        self.assertEqual(t2["id"], p2.id)
        missing = self.service.dispatch("take", PR.take_request(host="word", slot="one"))
        self.assertFalse(PR.manifest_bool(missing, "ok"))


class TestManifestAndHttp(ServiceCase):
    def setUp(self):
        super().setUp()
        self.server = SVC.make_automation_server("127.0.0.1", 0, service=self.service)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def post(self, endpoint, body, *, fmt=None):
        url = self.base + PR.ENDPOINTS[endpoint] + (f"?format={fmt}" if fmt else "")
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "X-Formularly-Client": "local"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.read().decode("utf-8"), response.headers.get("Content-Type", "")

    def test_health_manifest_and_json(self):
        with urllib.request.urlopen(urllib.request.Request(self.base + PR.ENDPOINTS["health"], headers={"X-Formularly-Client": "local"}), timeout=10) as response:
            body = response.read().decode("utf-8")
        manifest = PR.parse_manifest(body)
        self.assertTrue(PR.manifest_bool(manifest, "ok"))
        self.assertEqual(manifest["protocol"], PR.PROTOCOL)
        self.assertEqual(manifest["service"], "formularly-word-automation")
        with urllib.request.urlopen(urllib.request.Request(self.base + PR.ENDPOINTS["health"] + "?format=json", headers={"X-Formularly-Client": "local"}), timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertIn("prepare", payload["actions"])

    def test_prepare_over_http_manifest(self):
        payload = sample_payload()
        body, content_type = self.post("prepare", PR.prepare_request("insert-inline", payload))
        self.assertIn("text/plain", content_type)
        manifest = PR.parse_manifest(body)
        self.assertTrue(PR.manifest_bool(manifest, "ok"))
        self.assertEqual(manifest["id"], payload.id)
        self.assertTrue(Path(manifest["png"]).exists())
        self.assertTrue(Path(manifest["meta_xml"]).exists())

    def test_prepare_over_http_json(self):
        payload = sample_payload(display=True)
        request = PR.prepare_request("insert-display", payload)
        request["response_format"] = "json"
        body, content_type = self.post("prepare", request)
        self.assertIn("application/json", content_type)
        result = json.loads(body)
        self.assertTrue(result["ok"])
        self.assertTrue(result["display"])
        self.assertEqual(result["position_half_points"], 0)

    def test_resolve_and_stage_over_http(self):
        payload = sample_payload()
        staged_body, _ = self.post("stage", PR.stage_request(payload))
        self.assertTrue(PR.manifest_bool(PR.parse_manifest(staged_body), "ok"))
        taken_body, _ = self.post("take", PR.take_request())
        taken = PR.parse_manifest(taken_body)
        self.assertTrue(PR.manifest_bool(taken, "ok"))
        resolved_body, _ = self.post("resolve", PR.resolve_request(
            alt_text=P.build_alt_text(payload),
            custom_xml=P.build_meta_xml(payload),
        ))
        resolved = PR.parse_manifest(resolved_body)
        self.assertEqual(resolved["id"], payload.id)

    def test_errors_and_not_found(self):
        url = self.base + PR.ENDPOINTS["prepare"]
        request = urllib.request.Request(url, data=b"{not json", headers={"Content-Type": "application/json", "X-Formularly-Client": "local"})
        with urllib.request.urlopen(request, timeout=10) as response:
            manifest = PR.parse_manifest(response.read().decode("utf-8"))
        self.assertFalse(PR.manifest_bool(manifest, "ok"))
        self.assertIn("invalid JSON", manifest["error"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(urllib.request.Request(self.base + "/api/automation/unknown", headers={"X-Formularly-Client": "local"}), timeout=10)
        self.assertEqual(ctx.exception.code, 404)

    def test_manifest_format_helpers(self):
        text = PR.encode_manifest({"ok": True, "id": "abc", "error": "", "alt_text": "line1\nline2"})
        self.assertTrue(text.startswith(PR.PROTOCOL + "\n"))
        parsed = PR.parse_manifest(text)
        self.assertEqual(parsed["ok"], "1")
        self.assertNotIn("\n", parsed["alt_text"])
        with self.assertRaises(PR.ProtocolError):
            PR.parse_manifest("wrong\nok=1")
        with self.assertRaises(PR.ProtocolError):
            PR.parse_manifest(PR.PROTOCOL + "\nbroken-line")
        self.assertEqual(PR.endpoint_url("http://x/", "health"), "http://x/api/automation/health")
        with self.assertRaises(PR.ProtocolError):
            PR.endpoint_url("http://x", "nope")


if __name__ == "__main__":
    unittest.main()
