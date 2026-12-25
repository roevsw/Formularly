"""The payload printed in the format document stays in step with the model."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import _support as S  # noqa: F401  (sets up sys.path)

from equation_editor.formularly_object import canonical_json, payload_hash, validate_payload

ROOT = Path(__file__).resolve().parents[3]
DOC = ROOT / "docs" / "FORMULARLY-EQUATION-OBJECT.md"
EXAMPLE = ROOT / "docs" / "example-payload.json"


class DocumentationExampleTests(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_example_validates_and_hashes_match(self):
        rep = validate_payload(self.payload)
        self.assertTrue(rep.ok, rep.to_dict())
        self.assertEqual(rep.warnings, [])
        self.assertEqual(self.payload["id"], "eq_01HQZ8XK7M4R")
        self.assertEqual(self.payload["render"]["baseline_half_points"], -24)
        self.assertEqual(self.payload["render"]["width_emu"], 1223010)
        self.assertEqual(self.payload["hashes"]["payload"], payload_hash(self.payload))
        self.assertEqual(len(canonical_json(self.payload).encode("utf-8")), 2037)

    def test_document_prints_the_same_payload(self):
        text = DOC.read_text(encoding="utf-8")
        blocks = re.findall(r"```json\n(.*?)\n```", text, re.S)
        found = [json.loads(b) for b in blocks
                 if '"format": "formularly-equation"' in b and '"render"' in b]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0], self.payload)

    def test_document_names_every_error_family(self):
        text = DOC.read_text(encoding="utf-8")
        for family in ("payload.", "ast.", "render.", "hash.", "opc.", "png.", "svg.",
                       "ole.", "store.", "anchor.", "ppt.", "word.compatibility_mode"):
            self.assertIn(family, text)


if __name__ == "__main__":
    unittest.main()
