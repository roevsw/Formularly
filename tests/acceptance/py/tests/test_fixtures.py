import copy
import re
import unittest
from pathlib import Path

from formularly_acceptance.fixtures import load_suite, DEFAULT_SUITE_DIR
from formularly_acceptance.schema import (
    validate_case, validate_matcher, validate_property_spec, validate_benchmark_spec,
    validate_manifest, validate_suite_data,
)

SUITE = load_suite()


def valid_case():
    return {
        "id": "sample.case.one",
        "description": "A sample case.",
        "op": "evaluate",
        "input": "1+1",
        "expect": {"result": {"exact": "2"}},
    }


class FixtureSuiteTests(unittest.TestCase):
    def test_suite_loads_and_validates(self):
        self.assertEqual(SUITE["validation_errors"], [])
        self.assertEqual(SUITE["manifest"]["name"], "formularly-calculator-acceptance")
        self.assertEqual(SUITE["manifest"]["version"], "1.0.0")
        self.assertEqual(len(SUITE["cases"]), 407)
        self.assertEqual(len(SUITE["properties"]), 17)
        self.assertEqual(len(SUITE["benchmarks"]), 9)
        self.assertEqual(len(SUITE["manifest"]["acceptanceChecks"]), 14)
        self.assertTrue(SUITE["manifest"]["requireAcceptanceChecks"])

    def test_unique_ids_and_groups(self):
        ids = set()
        for case in SUITE["cases"]:
            self.assertRegex(case["id"], r"^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$")
            self.assertNotIn(case["id"], ids)
            ids.add(case["id"])
            self.assertTrue(case["file"].endswith(".json"))
            self.assertTrue(case["description"].strip())
            self.assertTrue(case["group"])
        for spec in SUITE["properties"] + SUITE["benchmarks"]:
            self.assertNotIn(spec["id"], ids)

    def test_acceptance_checks_mapping(self):
        by_id = {case["id"]: case for case in SUITE["cases"]}
        seen = set()
        for entry in SUITE["manifest"]["acceptanceChecks"]:
            self.assertRegex(entry["id"], r"^math-\d{2}$")
            self.assertNotIn(entry["id"], seen)
            seen.add(entry["id"])
            fixture = by_id[entry["fixture"]]
            self.assertEqual(fixture["acceptance"], entry["id"])
            self.assertIn("acceptance", fixture["tags"])
        for i in range(1, 15):
            self.assertIn(f"math-{i:02d}", seen)

    def test_groups_cover_mathematics_areas(self):
        groups = {case["group"] for case in SUITE["cases"]}
        for expected in ["arithmetic", "functions", "complex", "bases", "statistics", "distributions",
                         "matrices", "calculus", "solving", "cas", "session", "input-formats", "roundtrip", "errors"]:
            self.assertIn(expected, groups)
        self.assertGreaterEqual(sum(1 for case in SUITE["cases"] if "expectError" in case), 20)
        self.assertGreaterEqual(sum(1 for case in SUITE["cases"] if case["group"] == "errors"), 25)

    def test_parity_file(self):
        parity = SUITE["parity"]
        self.assertGreaterEqual(len(parity["literals"]), 6)
        self.assertGreaterEqual(len(parity["complexLiterals"]), 6)
        self.assertGreaterEqual(len(parity["canonicalText"]), 3)
        self.assertGreaterEqual(len(parity["expressions"]), 10)
        self.assertGreaterEqual(len(parity["equivalenceVerdicts"]), 5)
        self.assertGreaterEqual(len(parity["matcherVerdicts"]), 15)
        self.assertEqual(len(parity["prng"]["values"]), 8)
        for value in parity["prng"]["values"]:
            self.assertTrue(isinstance(value, int) and 0 <= value <= 0xFFFFFFFF)

    def test_valid_cases_and_matchers(self):
        self.assertEqual(validate_case(valid_case()), [])
        self.assertEqual(validate_matcher({"exact": "1/2", "decimal": "0.5"}), [])
        self.assertEqual(validate_matcher({"anyOf": [{"approx": 1, "tolerance": 1e-9}, {"expression": "x+1"}]}), [])
        self.assertEqual(validate_matcher({"solutions": {"x": ["2", "3"]}}), [])
        self.assertEqual(validate_matcher({"solutionsApprox": [{"x": 2, "y": 1}], "tolerance": 1e-6}), [])
        self.assertEqual(validate_matcher({"matrix": [["1", "0"], ["0", "1"]], "tolerance": 1e-9}), [])
        self.assertEqual(validate_matcher({"list": ["1", {"exact": "2"}]}), [])
        self.assertEqual(validate_property_spec(SUITE["properties"][0]), [])
        self.assertEqual(validate_benchmark_spec(SUITE["benchmarks"][0]), [])
        self.assertEqual(validate_manifest(SUITE["manifest"]), [])

    def test_case_validation_rejects_malformed(self):
        mutations = [
            lambda c: c.__setitem__("op", "teleport"),
            lambda c: c.__setitem__("id", "Bad Id"),
            lambda c: c.__setitem__("description", ""),
            lambda c: c.pop("input"),
            lambda c: c.__setitem__("options", []),
            lambda c: c.__setitem__("expect", {}),
            lambda c: c.__setitem__("expect", {"result": {"unknownKey": 1}}),
            lambda c: c.__setitem__("expect", {"result": {"exact": "not a number"}}),
            lambda c: c.__setitem__("expect", {"result": {"exact": "1/2", "tolerance": -1}}),
            lambda c: c.__setitem__("expect", {"result": {"matrix": [[1, 2], [3]]}}),
            lambda c: c.__setitem__("expect", {"result": {"expression": "x+*"}}),
            lambda c: c.__setitem__("expect", {"result": {"anyOf": []}}),
            lambda c: c.__setitem__("expect", {"result": {"regex": "["}}),
            lambda c: c.__setitem__("expect", {"steps": {"minCount": -1}}),
            lambda c: c.__setitem__("expectError", {"code": "not_a_code"}),
            lambda c: c.__setitem__("expectError", {"position": -1}),
            lambda c: c.__setitem__("expectError", {"messagePattern": "("}),
            lambda c: (c.__setitem__("expectError", {"code": "syntax_error"})),
            lambda c: c.pop("expect"),
            lambda c: c.__setitem__("acceptance", "math-99x"),
            lambda c: c.__setitem__("tags", "acceptanceChecks"),
        ]
        for index, mutate in enumerate(mutations):
            case = valid_case()
            mutate(case)
            self.assertGreater(len(validate_case(case)), 0, f"mutation {index}: {case}")

    def test_nested_matcher_typos(self):
        self.assertGreater(len(validate_matcher({"fields": {"slope": {"apx": 1}}})), 0)
        self.assertGreater(len(validate_matcher({"not": {"exact": "1", "bogus": True}})), 0)
        self.assertGreater(len(validate_matcher({"list": [{"noSuchKey": 1}]})), 0)
        self.assertGreater(len(validate_matcher({"approx": "1"})), 0)
        self.assertGreater(len(validate_matcher({"tolerance": 1e-9})), 0)
        self.assertGreater(len(validate_matcher({"sigFigs": 0})), 0)
        self.assertGreater(len(validate_matcher({"scientific": "yes"})), 0)
        self.assertGreater(len(validate_matcher({"aspect": "nope"})), 0)

    def test_property_and_benchmark_validation(self):
        base_prop = {"id": "properties.sample.one", "kind": "integral_power", "description": "x", "iterations": 3, "seed": 1}
        self.assertEqual(validate_property_spec(base_prop), [])
        for bad in [{"kind": "no_such_kind"}, {"iterations": 0}, {"iterations": 501}, {"seed": -1}]:
            self.assertGreater(len(validate_property_spec({**base_prop, **bad})), 0)
        base_bench = {"id": "bench.sample.one", "description": "x", "op": "evaluate", "input": "1+1", "budgetMs": 10, "verify": {"result": {"exact": "2"}}}
        self.assertEqual(validate_benchmark_spec(base_bench), [])
        for bad in [{"budgetMs": 0}, {"runs": 0}, {"verify": None}, {"op": "bogus"}]:
            mutated = {**base_bench, **bad}
            if bad.get("verify", "missing") is None:
                mutated.pop("verify")
            self.assertGreater(len(validate_benchmark_spec(mutated)), 0)

    def test_suite_validation_duplicates_and_acceptanceChecks(self):
        manifest = {"name": "mini", "version": "1.0.0", "files": ["cases.json"], "requireAcceptanceChecks": False, "acceptanceChecks": []}
        cases = [valid_case(), {**valid_case(), "id": "sample.case.two"}]
        data = {"manifest": manifest, "files": {"cases.json": cases}, "properties": [], "benchmarks": []}
        self.assertEqual(validate_suite_data(data), [])
        dup = {"manifest": manifest, "files": {"cases.json": [valid_case(), valid_case()]}, "properties": [], "benchmarks": []}
        self.assertTrue(any("duplicate id" in e for e in validate_suite_data(dup)))
        broken = copy.deepcopy(SUITE["manifest"])
        broken["acceptanceChecks"][0]["fixture"] = "does.not.exist"
        errors = validate_suite_data({"manifest": broken, "files": SUITE["files"], "properties": SUITE["properties"], "benchmarks": SUITE["benchmarks"]})
        self.assertGreater(len(errors), 0)
        missing = copy.deepcopy(SUITE["manifest"])
        missing["acceptanceChecks"].pop()
        errors = validate_suite_data({"manifest": missing, "files": SUITE["files"], "properties": SUITE["properties"], "benchmarks": SUITE["benchmarks"]})
        self.assertTrue(any("14 acceptance" in e for e in errors))

    def test_default_suite_dir(self):
        self.assertTrue(str(DEFAULT_SUITE_DIR).endswith("fixtures"))
        with self.assertRaises(Exception):
            load_suite("/definitely/not/a/directory")


if __name__ == "__main__":
    unittest.main()
