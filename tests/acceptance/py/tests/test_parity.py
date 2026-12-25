import json
import math
import unittest
from pathlib import Path

from formularly_acceptance import (
    parse_number_literal, parse_complex_literal, format_complex, canonical_text,
    evaluate_expression, equivalent_expressions, xorshift32, match_result,
)

PARITY = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "parity.json").read_text(encoding="utf-8"))


class ParityTests(unittest.TestCase):
    def test_number_literals(self):
        for item in PARITY["literals"]:
            self.assertEqual(str(parse_number_literal(item["input"])), item["value"], item["input"])

    def test_complex_literals(self):
        for item in PARITY["complexLiterals"]:
            re_part, im_part = parse_complex_literal(item["input"])
            self.assertEqual(str(re_part), item["re"], item["input"])
            self.assertEqual(str(im_part), item["im"], item["input"])
            again_re, again_im = parse_complex_literal(format_complex(re_part, im_part))
            self.assertEqual(again_re, re_part)
            self.assertEqual(again_im, im_part)

    def test_canonical_text(self):
        for item in PARITY["canonicalText"]:
            self.assertEqual(canonical_text(item["input"]), item["expected"], item["input"])

    def test_expressions(self):
        for item in PARITY["expressions"]:
            value = evaluate_expression(item["input"], item["env"])
            scale = max(1.0, abs(item["value"]))
            self.assertLessEqual(abs(value - item["value"]), 1e-12 * scale, item["input"])

    def test_prng(self):
        rng = xorshift32(PARITY["prng"]["seed"])
        values = [rng() for _ in PARITY["prng"]["values"]]
        self.assertEqual(values, PARITY["prng"]["values"])

    def test_equivalence_verdicts(self):
        for item in PARITY["equivalenceVerdicts"]:
            result = equivalent_expressions(item["expected"], item["actual"], item["options"])
            self.assertEqual(result["ok"], item["pass"], f"{item['expected']} vs {item['actual']}: {result.get('reason', '')}")

    def test_matcher_verdicts(self):
        for item in PARITY["matcherVerdicts"]:
            result = match_result(item["actual"], item["matcher"], {})
            self.assertEqual(result["pass"], item["pass"], f"{item['actual']} against {item['matcher']}: {result['failures']}")


if __name__ == "__main__":
    unittest.main()
