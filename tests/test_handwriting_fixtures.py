"""Offline handwriting fixtures shared with the JavaScript recognizer."""
import json
import unittest
from pathlib import Path

from equation_editor import tools

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'handwriting'


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


class HandwritingFixtureTests(unittest.TestCase):
    def recognise(self, strokes):
        return tools.invoke_tool('handwriting_to_equation', {'strokes': strokes})

    def test_glyph_fixtures(self):
        cases = load('glyphs.json')['cases']
        self.assertGreaterEqual(len(cases), 30)
        for case in cases:
            with self.subTest(case=case['name']):
                result = self.recognise(case['strokes'])
                self.assertTrue(result['ok'])
                self.assertEqual(result['latex'], case['latex'])
                self.assertGreater(result['confidence'], 0.1)

    def test_two_stroke_x_fixtures(self):
        cases = load('two-stroke-x.json')['cases']
        self.assertGreaterEqual(len(cases), 9)
        for case in cases:
            with self.subTest(case=case['name']):
                result = self.recognise(case['strokes'])
                self.assertTrue(result['ok'])
                self.assertEqual(result['latex'], case['latex'])
                if case['latex'] == 'x':
                    self.assertGreater(result['confidence'], 0.4)

    def test_expression_fixtures(self):
        for case in load('expressions.json')['cases']:
            with self.subTest(case=case['name']):
                result = self.recognise(case['strokes'])
                self.assertTrue(result['ok'])
                self.assertEqual(result['latex'], case['latex'])

    def test_single_strokes_and_negative_controls(self):
        data = load('single-strokes.json')
        for case in data['cases']:
            with self.subTest(case=case['name']):
                self.assertEqual(self.recognise(case['strokes'])['latex'], case['latex'])
        for case in data['negativeControls']:
            with self.subTest(case=case['name']):
                result = self.recognise(case['strokes'])
                if 'forbiddenLatex' in case:
                    self.assertNotIn(case['forbiddenLatex'], result['latex'])
                if 'expectLatex' in case:
                    self.assertEqual(result['latex'], case['expectLatex'])


if __name__ == '__main__':
    unittest.main()
