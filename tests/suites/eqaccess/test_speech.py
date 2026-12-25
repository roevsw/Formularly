import json
import unittest
from pathlib import Path

from equation_editor.eqaccess import ast as A, speech as S

ch = lambda v, r=None: {"type": "char", "value": v, "role": r} if r else {"type": "char", "value": v}
tx = lambda t, r="text": {"type": "text", "text": t, "role": r}
tpl = lambda name, slots, props=None: {"type": "template", "template": name, "slots": slots, "props": props or {}}


class LatexSpeechTests(unittest.TestCase):
    def test_fractions_roots_and_scripts(self):
        cases = [
            (r"\frac{1}{2}", "1 over 2"),
            (r"\frac{1}{3}+\frac{1}{6}", "1 over 3 plus 1 over 6"),
            (r"\dfrac{a+b}{c}", "a plus b over c"),
            (r"\sqrt{2}", "square root of 2"),
            (r"\sqrt[3]{x}", "cube root of x"),
            (r"\sqrt[n]{x}", "n root of x"),
            (r"x^2-5x+6=0", "x squared minus 5 x plus 6 equals 0"),
            (r"x^{n+1}", "x to the power of n plus 1"),
            (r"x_i^3", "x subscript i cubed"),
            (r"12.5*2", "12.5 times 2"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(S.latex_to_speech(source), expected)

    def test_functions_nary_and_matrices(self):
        cases = [
            (r"\sin(30)", "sine of 30"),
            (r"\frac{\sin x}{x}", "sine x over x"),
            (r"\ln(e^2)", "natural log of e squared"),
            (r"\int_0^1 x^2 \, dx", "integral from 0 to 1 of x squared d x"),
            (r"\sum_{k=1}^{n} k^2", "sum from k equals 1 to n of k squared"),
            (r"\lim_{x \to 0} \frac{\sin x}{x}", "limit as x right arrow 0 of sine x over x"),
            (r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}", "2 by 2 matrix: 1, 2; 3, 4"),
            (r"\begin{cases} x & x \ge 0 \\ -x & x < 0 \end{cases}",
             "cases: x comma x greater than or equal to 0; minus x comma x less than 0"),
            (r"\text{speed} = \frac{d}{t}", "speed equals d over t"),
            (r"\operatorname{sin}^2 x", "sine squared x"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(S.latex_to_speech(source), expected)

    def test_symbols_accents_and_arrows(self):
        cases = [
            (r"\alpha + \beta \le \infty", "alpha plus beta less than or equal to infinity"),
            (r"a \times b \div c", "a times b divided by c"),
            (r"\vec{v}", "vector v"),
            (r"\hat{x}", "x hat"),
            (r"\overline{AB}", "A B bar"),
            (r"\overset{+}{x}", "x with plus above"),
            (r"\xrightarrow[heat]{ignition}", "right arrow with ignition above and heat below"),
            (r"90^\circ", "90 degrees"),
            (r"10!", "10 factorial"),
            (r"\binom{5}{2}", "5 choose 2"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(S.latex_to_speech(source), expected)

    def test_spoken_output_never_leaks_markup(self):
        inputs = [
            r"\frac{1}{3}+\frac{1}{6}", "x^2-5x+6=0", r"\sqrt[3]{x^2+1}",
            r"\int_0^1 \frac{x^2}{2} \, dx", r"\sum_{k=1}^{n} k",
            r"\ce{2H2 + O2 -> 2H2O}", r"\ce{Fe^{2+} + MnO4^- -> Fe^{3+} + Mn^{2+}}",
            r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}",
        ]
        for source in inputs:
            with self.subTest(source=source):
                spoken = S.speak_math(source)
                self.assertTrue(spoken)
                self.assertNotRegex(spoken, r"[\\^_{}]")


class AstSpeechTests(unittest.TestCase):
    def test_templates(self):
        cases = [
            (tpl("frac", [[ch("1")], [ch("2")]]), "1 over 2"),
            (tpl("mixed", [[ch("2")], [ch("1")], [ch("2")]]), "2 and 1 over 2"),
            (tpl("root", [[ch("x")]]), "square root of x"),
            (tpl("root", [[ch("x")], [ch("3")]], {"index": True}), "cube root of x"),
            (tpl("root", [[ch("y")], [ch("5")]], {"index": True}), "5 root of y"),
            (tpl("scripts", [[ch("x")], [], [ch("2")]], {"hasSup": True}), "x squared"),
            (tpl("scripts", [[ch("x")], [ch("n")], [ch("3")]], {"hasSub": True, "hasSup": True}), "x subscript n cubed"),
            (tpl("scripts", [[ch("x")], [], [ch("n")]], {"hasSup": True}), "x to the power of n"),
            (tpl("binom", [[ch("5")], [ch("2")]]), "5 choose 2"),
            (tpl("nary", [[tpl("scripts", [[ch("x")], [], [ch("2")]])], [ch("0")], [ch("1")]], {"op": "∫"}),
             "integral from 0 to 1 of x squared"),
            (tpl("nary", [[ch("k")], [ch("k"), ch("="), ch("1")], [ch("n")]], {"op": "∑"}),
             "sum from k equals 1 to n of k"),
            (tpl("fence", [[ch("x"), ch("+"), ch("1")]], {"left": "(", "right": ")"}),
             "open parenthesis x plus 1 close parenthesis"),
            (tpl("cases", [[ch("x"), ch("≥"), ch("0")], [ch("−"), ch("x")]]),
             "cases: x greater than or equal to 0; minus x"),
            (tpl("accent", [[ch("x")]], {"kind": "hat"}), "x hat"),
            (tpl("accent", [[ch("v")]], {"kind": "vec"}), "vector v"),
            (tpl("overunder", [[ch("x")], [tx("label")]], {"kind": "overset"}), "x with label above"),
            (tpl("arrow", [[tx("heat")], []], {"kind": "rightarrow"}), "right arrow with heat above"),
            (tpl("chem-formula", [[ch("H", "chem"), tpl("scripts", [[], [ch("2")], []]), ch("O", "chem")]]), "H 2 O"),
        ]
        for node, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(S.ast_to_speech(node), expected)

    def test_matrix_and_sequences(self):
        matrix = {"type": "matrix",
                  "rows": [{"cells": [[ch("1")], [ch("2")]]}, {"cells": [[ch("3")], [ch("4")]]}],
                  "props": {}}
        self.assertEqual(S.ast_to_speech(matrix), "2 by 2 matrix: 1, 2; 3, 4")
        self.assertEqual(S.ast_to_speech([ch("1"), ch("2"), ch(".", "punctuation"), ch("5")]), "12.5")
        self.assertEqual(S.ast_to_speech([ch("x"), ch("="), ch("2")]), "x equals 2")
        self.assertEqual(S.ast_to_speech([tx("sin", "function"), ch("("), ch("x"), ch(")")]), "sine of x")
        self.assertEqual(S.ast_to_speech([tx("cos", "function"), ch(" "), ch("x")]), "cosine x")
        self.assertEqual(S.ast_to_speech([ch("∫")]), "integral")

    def test_speak_math_dispatch(self):
        self.assertEqual(S.speak_math(r"\frac{1}{2}"), "1 over 2")
        self.assertEqual(S.speak_math("2+3×4"), "2 plus 3 times 4")
        self.assertEqual(S.speak_math("speed of light"), "speed of light")
        self.assertEqual(S.speak_math(""), "")
        self.assertEqual(S.speak_math(None), "")
        self.assertEqual(S.speak_math(42), "42")
        self.assertEqual(S.speak_math({"type": "math", "children": [ch("x"), ch("="), ch("2")]}), "x equals 2")
        self.assertEqual(S.speak_math({"doc": tpl("frac", [[ch("1")], [ch("2")]]), "warnings": []}), "1 over 2")
        self.assertEqual(S.speak_math({"latex": "x^2"}), "x squared")
        self.assertEqual(S.speak_math([ch("a"), ch("+"), ch("b")]), "a plus b")
        self.assertEqual(S.speak_math({"latex": r"\ce{H2O}"}), "H 2 O")


class ChemistrySpeechTests(unittest.TestCase):
    def test_reactions_conditions_charges_and_states(self):
        cases = [
            ("2H2 + O2 -> 2H2O", "2 H 2 plus O 2 yields 2 H 2 O"),
            ("CaCO3 ->[heat] CaO + CO2", "Ca C O 3 yields with heat Ca O plus C O 2"),
            ("2H2 + O2 <=> 2H2O", "2 H 2 plus O 2 in equilibrium with 2 H 2 O"),
            ("AgNO3 + NaCl -> AgCl(s) + NaNO3", "Ag N O 3 plus Na Cl yields Ag Cl solid plus Na N O 3"),
            ("HCl(aq) + NaOH(aq) -> NaCl(aq) + H2O(l)",
             "H Cl aqueous plus Na O H aqueous yields Na Cl aqueous plus H 2 O liquid"),
            ("Fe^{2+} + MnO4^- -> Fe^{3+} + Mn^{2+}",
             "Fe 2 positive plus Mn O 4 negative yields Fe 3 positive plus Mn 2 positive"),
            ("MnO4^-", "Mn O 4 negative"),
            ("Fe^2+", "Fe 2 positive"),
            (r"\ce{CuSO4·5H2O -> CuSO4 + 5H2O}", "Cu S O 4 dot 5 H 2 O yields Cu S O 4 plus 5 H 2 O"),
            (r"\ce{CH4 + 2O2 ->[ignition] CO2 + 2H2O}",
             "C H 4 plus 2 O 2 yields with ignition C O 2 plus 2 H 2 O"),
            ("H₂O", "H 2 O"),
            ("Fe²⁺ + Cl⁻", "Fe 2 positive plus Cl negative"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(S.chem_speech(source), expected)


class LinearAndAltTextTests(unittest.TestCase):
    def test_linear_forms(self):
        self.assertEqual(S.linear_text(tpl("frac", [[ch("1")], [ch("2")]])), "1/2")
        self.assertEqual(S.linear_text(tpl("frac", [[ch("a"), ch("+"), ch("b")], [ch("c")]])), "(a + b)/c")
        self.assertEqual(S.linear_text(tpl("scripts", [[ch("x")], [], [ch("2")]])), "x²")
        self.assertEqual(S.linear_text(tpl("scripts", [[ch("x")], [ch("n")], [ch("3")]])), "xₙ³")
        self.assertEqual(S.linear_text(tpl("scripts", [[ch("x")], [], [ch("m"), ch("+"), ch("1")]])), "x^(m + 1)")
        self.assertEqual(S.linear_text(tpl("root", [[ch("x")]])), "√x")
        self.assertEqual(S.linear_text(tpl("root", [[ch("x")], [ch("3")]], {"index": True})), "√[3](x)")
        matrix = A.matrix([[[ch("1")], [ch("2")]], [[ch("3")], [ch("4")]]], {"fence": "bracket"})
        self.assertEqual(S.linear_text(matrix), "[1, 2; 3, 4]")
        self.assertEqual(S.linear_text(tpl("fence", [[ch("x"), ch("+"), ch("1")]], {"left": "(", "right": ")"})), "(x + 1)")
        self.assertEqual(S.linear_text(tpl("binom", [[ch("n")], [ch("k")]])), "C(n, k)")

    def test_alt_text_period_and_truncation(self):
        doc = A.normalize_math([ch("x"), ch("="), ch("2")])
        self.assertEqual(S.alt_text(doc), "x equals 2.")
        self.assertEqual(S.alt_text(doc, period=False), "x equals 2")
        self.assertEqual(S.alt_text(doc, style="linear"), "x = 2.")
        truncated = S.alt_text(doc, max_len=6)
        self.assertLessEqual(len(truncated), 6)
        self.assertTrue(truncated.endswith("…"))
        self.assertEqual(S.alt_text(None), "")

    def test_quadratic_fixture_speech(self):
        data = json.loads((Path(__file__).resolve().parent / "fixtures" / "quadratic.eqe").read_text(encoding="utf-8"))
        doc = data["ast"]
        spoken = S.ast_to_speech(doc)
        self.assertIn("square root of b squared", spoken)
        self.assertIn("over 2 a", spoken)
        self.assertEqual(S.linear_text(doc), "x = (-b ± √(b² - 4ac))/(2a)")


if __name__ == "__main__":
    unittest.main()
