import json
import unittest
from pathlib import Path

from equation_editor.eqaccess import a11y, ast as A, mathml as M, speech as S

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class SnapshotTests(unittest.TestCase):
    """Exact regression snapshots for the quadratic formula example."""

    @classmethod
    def setUpClass(cls):
        data = json.loads((FIXTURES / "quadratic.eqe").read_text(encoding="utf-8"))
        cls.doc = A.normalize_math(data["ast"])
        cls.plain = M.parse_mathml((FIXTURES / "plain.mathml").read_text(encoding="utf-8"))
        cls.snapshot = json.loads((FIXTURES / "accessibility_snapshot.json").read_text(encoding="utf-8"))

    def test_spoken_and_linear_snapshot(self):
        self.assertEqual(S.ast_to_speech(self.doc), self.snapshot["spoken"])
        self.assertEqual(S.linear_text(self.doc), self.snapshot["linear"])
        self.assertEqual(S.alt_text(self.doc), self.snapshot["alt_text"])

    def test_mathml_snapshot(self):
        self.assertEqual(
            M.to_mathml(self.doc, mode="core", alttext=a11y.accessible_name(self.doc, max_len=None)),
            self.snapshot["mathml_core"])
        self.assertEqual(M.to_mathml(self.doc, mode="core", semantics=False),
                         self.snapshot["mathml_core_no_semantics"])
        self.assertEqual(M.to_mathml(self.doc, mode="full", semantics=False),
                         self.snapshot["mathml_full_no_semantics"])

    def test_accessibility_attribute_snapshot(self):
        self.assertEqual(a11y.ooxml_picture_attrs(self.doc, index=1), self.snapshot["ooxml_attrs"])
        self.assertEqual(a11y.picture_metadata(self.doc), self.snapshot["picture_metadata"])
        self.assertEqual(a11y.svg_a11y_attrs(self.doc, lang="en"), self.snapshot["svg_attrs"])
        self.assertEqual(a11y.svg_a11y_markup(self.doc, lang="en"), self.snapshot["svg_markup"])
        self.assertEqual(a11y.html_equation(self.doc, lang="en"), self.snapshot["html_equation"])

    def test_plain_mathml_snapshot(self):
        self.assertEqual(A.to_plain_text(self.plain), self.snapshot["plain_mathml"]["plain_text"])
        self.assertEqual(S.ast_to_speech(self.plain), self.snapshot["plain_mathml"]["spoken"])
        self.assertEqual(S.linear_text(self.plain), self.snapshot["plain_mathml"]["linear"])


if __name__ == "__main__":
    unittest.main()
