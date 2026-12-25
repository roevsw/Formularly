import json
import re
import time
import unittest
from fractions import Fraction

from formularly_acceptance import (
    run_case, run_suite, run_benchmark, run_property, format_summary,
    validate_suite_data, validate_response, invoke_adapter,
)
from formularly_acceptance.rat import parse_number_literal


def make_suite(cases=None, properties=None, benchmarks=None, defaults=None):
    manifest = {
        "name": "test-suite", "version": "1.0.0", "files": ["cases.json"],
        "requireAcceptanceChecks": False, "acceptanceChecks": [],
        "defaults": defaults if defaults is not None else {"options": {}},
    }
    suite = {
        "manifest": manifest,
        "files": {"cases.json": cases or []},
        "properties": properties or [],
        "benchmarks": benchmarks or [],
    }
    suite["validation_errors"] = validate_suite_data(suite)
    suite["cases"] = [
        {**case, "file": "cases.json", "group": case.get("group", "cases")}
        for case in (cases or [])
    ]
    assert suite["validation_errors"] == [], suite["validation_errors"]
    return suite


def number_case(case_id, expected, **extra):
    return {
        "id": case_id, "description": f"Expects {expected}.", "op": "evaluate",
        "input": "1+1", "expect": {"result": {"exact": expected}}, **extra,
    }


def exact_adapter(value):
    def adapter(request):
        return {"ok": True, "result": {"kind": "number", "exact": str(value), "decimal": str(value), "value": str(value)}}
    return adapter


class RunnerTests(unittest.TestCase):
    def test_run_case_sync_async_and_object_adapters(self):
        case = number_case("runner.case.one", "14", options={"exact": True}, group="cases")
        seen = []

        def adapter(request):
            seen.append(request)
            return {"ok": True, "result": {"kind": "number", "exact": "14", "decimal": "14"}}

        result = run_case(adapter, case, {"options": {"angleMode": "deg", "exact": False}}, {})
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["id"], "runner.case.one")
        self.assertEqual(result["group"], "cases")
        self.assertEqual(seen[0]["id"], "runner.case.one")
        self.assertEqual(seen[0]["op"], "evaluate")
        self.assertEqual(seen[0]["options"], {"angleMode": "deg", "exact": True})

        async def async_adapter(request):
            return exact_adapter(14)(request)

        self.assertEqual(run_case(async_adapter, case)["status"], "pass")

        class ObjectAdapter:
            def invoke(self, request):
                return exact_adapter(14)(request)

        self.assertEqual(run_case(ObjectAdapter(), case)["status"], "pass")

    def test_run_case_failures_and_protocol_errors(self):
        case = number_case("runner.case.two", "14")
        wrong = run_case(exact_adapter(15), case)
        self.assertEqual(wrong["status"], "fail")
        self.assertIn("expected 14", wrong["failures"][0])

        def boom(request):
            raise RuntimeError("engine exploded")

        threw = run_case(boom, case)
        self.assertEqual(threw["status"], "error")
        self.assertIn("engine exploded", threw["failures"][0])

        bad_responses = [
            None, "not an object", {"ok": "yes", "result": 1}, {"ok": True},
            {"ok": True, "result": None}, {"ok": True, "result": ""},
            {"ok": True, "result": 1, "steps": "bad"}, {"ok": False},
            {"ok": False, "error": {"code": "", "message": "x"}},
            {"ok": False, "error": {"code": "syntax_error", "message": ""}},
            {"ok": False, "error": {"code": "syntax_error", "message": "x", "position": -1}},
        ]
        for response in bad_responses:
            result = run_case(lambda request, response=response: response, case)
            self.assertEqual(result["status"], "error", response)
            self.assertTrue(result["failures"][0].startswith("protocol error:"), result["failures"][0])
        self.assertTrue(validate_response({"ok": True, "result": {"kind": "number", "value": "1"}})["ok"])
        self.assertTrue(validate_response({"ok": False, "error": {"code": "domain_error", "message": "bad"}})["ok"])
        self.assertIn("threw", invoke_adapter(boom, {}))
        self.assertIn("protocolError", invoke_adapter(None, {}))

    def test_error_expectations(self):
        case = {
            "id": "runner.error.one", "description": "Syntax error.", "op": "evaluate", "input": "2+*3",
            "expectError": {"code": "syntax_error", "position": 2, "messageIncludes": ["*"]},
        }
        good = run_case(lambda r: {"ok": False, "error": {"code": "syntax_error", "message": "Unexpected '*'", "position": 2}}, case)
        self.assertEqual(good["status"], "pass")
        self.assertEqual(run_case(lambda r: {"ok": False, "error": {"code": "domain_error", "message": "x", "position": 2}}, case)["status"], "fail")
        self.assertEqual(run_case(lambda r: {"ok": False, "error": {"code": "syntax_error", "message": "Unexpected '*'", "position": 1}}, case)["status"], "fail")
        self.assertEqual(run_case(lambda r: {"ok": True, "result": {"value": "1"}}, case)["status"], "fail")

    def test_run_suite_filters_and_report(self):
        suite = make_suite(cases=[
            number_case("runner.group.a", "2", group="alpha"),
            number_case("runner.group.b", "2", group="beta"),
            number_case("runner.group.c", "99", group="beta"),
        ])
        adapter = exact_adapter(2)
        only_alpha = run_suite(adapter, suite, {"groups": ["alpha"], "runProperties": False, "runBenchmarks": False})
        self.assertEqual([r["id"] for r in only_alpha["results"]], ["runner.group.a"])
        self.assertTrue(only_alpha["summary"]["ok"])
        self.assertEqual(only_alpha["summary"]["totals"]["passed"], 1)

        by_id = run_suite(adapter, suite, {"ids": ["runner.group.b"], "runProperties": False, "runBenchmarks": False})
        self.assertEqual([r["id"] for r in by_id["results"]], ["runner.group.b"])

        full = run_suite(adapter, suite, {"runProperties": False, "runBenchmarks": False})
        self.assertEqual(full["summary"]["cases"]["total"], 3)
        self.assertEqual(full["summary"]["cases"]["failed"], 1)
        self.assertFalse(full["summary"]["ok"])
        self.assertEqual(full["language"], "python")
        self.assertEqual(full["protocolVersion"], 1)
        self.assertFalse(full["options"]["runBenchmarks"])
        json.dumps(full)
        summary = format_summary(full)
        self.assertIn("RESULT: FAIL", summary)
        self.assertIn("runner.group.c", summary)
        self.assertIn("RESULT: PASS", format_summary(only_alpha))

    def test_fraction_property(self):
        spec = {"id": "properties.test.rational-add", "kind": "rational_add_commutes", "description": "Fraction addition.", "iterations": 3, "seed": 7}

        def fraction_adapter(request):
            parts = [parse_number_literal(text) for text in re.findall(r"-?\d+(?:/\d+)?", request["input"])]
            if "+" in request["input"] and len(parts) == 2:
                value = parts[0] + parts[1]
                return {"ok": True, "result": {"kind": "number", "exact": str(value), "value": str(value)}}
            return {"ok": False, "error": {"code": "syntax_error", "message": "not a fraction sum"}}

        passing = run_property(fraction_adapter, spec)
        self.assertEqual(passing["status"], "pass")
        self.assertEqual(passing["checked"], 3)
        self.assertEqual(passing["requests"], 6)
        self.assertEqual(passing["failures"], [])
        broken = run_property(exact_adapter(0), spec)
        self.assertEqual(broken["status"], "fail")
        self.assertIn("fraction sum mismatch", broken["failures"][0])
        self.assertTrue(broken.get("context"))

    def test_integral_property(self):
        spec = {"id": "properties.test.integral", "kind": "integral_power", "description": "Power integrals.", "iterations": 4, "seed": 11}

        def adapter(request):
            match = re.match(r"^x\^(\d+)$", request["input"])
            n = 0 if request["input"] == "1" else (1 if request["input"] == "x" else int(match.group(1)) if match else 0)
            value = 1 / (n + 1)
            return {"ok": True, "result": {"kind": "number", "approx": value, "value": str(value)}}

        passing = run_property(adapter, spec)
        self.assertEqual(passing["status"], "pass")
        self.assertEqual(passing["checked"], 4)
        self.assertEqual(passing["requests"], 4)
        wrong = run_property(exact_adapter(0), spec)
        self.assertEqual(wrong["status"], "fail")
        self.assertIn("integral", wrong["failures"][0])
        unsupported = run_property(lambda r: {"ok": False, "error": {"code": "unsupported_operation", "message": "no calculus"}}, spec)
        self.assertEqual(unsupported["status"], "skip")
        self.assertIn("unsupported_operation", unsupported["reason"])
        unknown = run_property(adapter, {**spec, "kind": "no_such_kind"})
        self.assertEqual(unknown["status"], "fail")

    def test_benchmarks(self):
        spec = {
            "id": "bench.test.answer", "description": "Compute the answer.", "op": "evaluate",
            "input": "40+2", "runs": 2, "warmup": 1, "budgetMs": 5000,
            "verify": {"result": {"exact": "42"}},
        }
        calls = {"n": 0}

        def adapter(request):
            calls["n"] += 1
            return exact_adapter(42)(request)

        passing = run_benchmark(adapter, spec)
        self.assertEqual(passing["status"], "pass")
        self.assertTrue(passing["verified"])
        self.assertEqual(calls["n"], 3)
        self.assertEqual(len(passing["durationsMs"]), 2)
        self.assertGreaterEqual(passing["medianMs"], 0)
        self.assertLessEqual(passing["minMs"], passing["medianMs"])
        self.assertLessEqual(passing["medianMs"], passing["maxMs"])
        self.assertEqual(passing["scaledBudgetMs"], 5000)

        slow_spec = {**spec, "budgetMs": 0.01, "warmup": 0, "runs": 1}

        def slow_adapter(request):
            time.sleep(0.005)
            return exact_adapter(42)(request)

        slow = run_benchmark(slow_adapter, slow_spec)
        self.assertEqual(slow["status"], "fail")
        self.assertIn("exceeds budget", slow["failures"][0])
        scaled = run_benchmark(slow_adapter, slow_spec, {}, {"budgetScale": 100000})
        self.assertEqual(scaled["status"], "pass")
        wrong = run_benchmark(exact_adapter(41), spec)
        self.assertEqual(wrong["status"], "fail")
        self.assertFalse(wrong["verified"])
        unsupported = run_benchmark(lambda r: {"ok": False, "error": {"code": "unsupported_operation", "message": "no"}}, spec)
        self.assertEqual(unsupported["status"], "skip")
        malformed = run_benchmark(lambda r: {"ok": True}, spec)
        self.assertEqual(malformed["status"], "error")

    def test_suite_properties_benchmarks_and_strict(self):
        suite = make_suite(
            cases=[number_case("runner.strict.case", "14")],
            properties=[{"id": "properties.test.skip", "kind": "rational_add_commutes", "description": "Skipped.", "iterations": 1, "seed": 1}],
            benchmarks=[{
                "id": "bench.test.skip", "description": "Skipped benchmark.", "op": "evaluate", "input": "1+1",
                "runs": 1, "warmup": 0, "budgetMs": 1000, "verify": {"result": {"exact": "2"}},
            }],
        )

        def adapter(request):
            if request.get("id") == "runner.strict.case":
                return exact_adapter(14)(request)
            return {"ok": False, "error": {"code": "unsupported_operation", "message": "not implemented"}}

        permissive = run_suite(adapter, suite, {})
        self.assertTrue(permissive["summary"]["ok"])
        self.assertEqual(permissive["summary"]["totals"]["skipped"], 2)
        self.assertEqual(permissive["summary"]["totals"]["passed"], 1)
        strict_ops = run_suite(adapter, suite, {"strictOps": True})
        self.assertFalse(strict_ops["summary"]["ok"])
        self.assertEqual(strict_ops["summary"]["properties"]["failed"], 1)
        self.assertEqual(strict_ops["summary"]["benchmarks"]["failed"], 1)
        strict = run_suite(adapter, suite, {"strict": True})
        self.assertFalse(strict["summary"]["ok"])
        no_extras = run_suite(adapter, suite, {"runProperties": False, "runBenchmarks": False})
        self.assertEqual(no_extras["properties"], [])
        self.assertEqual(no_extras["benchmarks"], [])
        self.assertTrue(no_extras["summary"]["ok"])

    def test_invalid_suite_rejected(self):
        suite = make_suite(cases=[number_case("runner.invalid.case", "2")])
        suite["validation_errors"] = ["broken"]
        with self.assertRaises(ValueError):
            run_suite(exact_adapter(2), suite, {})


if __name__ == "__main__":
    unittest.main()
